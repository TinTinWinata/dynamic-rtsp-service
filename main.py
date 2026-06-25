from fastapi import FastAPI, HTTPException, UploadFile, File, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
import docker
import socket
import os
import time
import shutil
import re
from typing import Dict, List, Any, Optional
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Optional explicit override for the host advertised in stream URLs. When unset
# (the default), the host is derived dynamically from each incoming request, so
# the URLs always match whatever address the client used to reach this API and
# we don't have to hard-code an IP that changes (e.g. via DHCP).
SERVER_IP = os.getenv('SERVER_IP', '').strip()


def resolve_server_host(request: Request) -> str:
    """Host to advertise in rtsp/hls URLs: env override, else the request host."""
    if SERVER_IP:
        return SERVER_IP
    return request.url.hostname or "localhost"

STATIC_DIR = os.getenv("STATIC_DIR", "./static")
VIDEOS_DIR = os.getenv("VIDEOS_DIR", "./videos")
# When this API runs inside Docker (see docker-compose.yml), VIDEOS_DIR may be a
# container path (e.g. /app/videos). However, bind mounts in containers started
# via the host Docker daemon must reference *host* paths. Set HOST_VIDEOS_DIR to
# the absolute host path of the videos directory (e.g. /home/you/rtsp-service/videos).
HOST_VIDEOS_DIR = os.getenv("HOST_VIDEOS_DIR")
MAX_UPLOAD_BYTES = int(os.getenv("MAX_UPLOAD_BYTES", str(5 * 1024 * 1024 * 1024)))  # 5GB default
FFMPEG_IMAGE = os.getenv("FFMPEG_IMAGE", "cr.cynapse.ai/iop/ffmpeg:latest")
FFMPEG_GPU_PROBE_CACHE_SECONDS = int(os.getenv("FFMPEG_GPU_PROBE_CACHE_SECONDS", "60"))
FFMPEG_ENABLE_GPU = os.getenv("FFMPEG_ENABLE_GPU", "true").strip().lower() in {"1", "true", "yes", "on"}
NVIDIA_DRIVER_CAPABILITIES = os.getenv("NVIDIA_DRIVER_CAPABILITIES", "video,compute,utility")

_GPU_AVAILABLE_CACHE: Optional[bool] = None
_GPU_AVAILABLE_CACHE_TS: float = 0.0

app = FastAPI(
    title="RTSP Service API",
    description="API for deploying RTSP streams from MP4 video files using Docker",
    version="1.0.0"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=os.getenv("CORS_ALLOW_ORIGINS", "*").split(","),
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Serve the static dashboard at /app/
if os.path.isdir(STATIC_DIR):
    app.mount("/app", StaticFiles(directory=STATIC_DIR, html=True), name="app")

def get_docker_client():
    try:
        return docker.from_env()
    except docker.errors.DockerException as e:
        raise HTTPException(status_code=503, detail=f"Docker is not available: {str(e)}")

def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(('', 0))
        s.listen(1)
        port = s.getsockname()[1]
    return port

def is_port_available(port: int) -> bool:
    """Check if a port is available for binding"""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        try:
            s.bind(('', port))
            return True
        except OSError:
            return False

_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]+")

def sanitize_filename(filename: str) -> str:
    """
    Basic filename sanitization:
    - remove any path components
    - allow only a safe character set
    - disallow empty/hidden traversal results
    """
    base = os.path.basename(filename or "").strip()
    base = _SAFE_FILENAME_RE.sub("_", base)
    base = base.strip(" .")
    if not base or base in {".", ".."}:
        raise HTTPException(status_code=400, detail="Invalid filename")
    return base

def _build_ffmpeg_command(
    *,
    file_video_name: str,
    mediamtx_host: str,
    port: int,
    stream_name: str,
    codec: str,
    use_gpu: bool,
) -> str:
    output_url = f"rtsp://{mediamtx_host}:{port}/{stream_name}"
    rtsp_tail = f"-f rtsp -rtsp_transport tcp -buffer_size 4194304 {output_url}"

    if codec == "copy":
        print(f'Creating FFMPEG Command Using copy (remux): {file_video_name}')
        return (
            f"ffmpeg -readrate 1 -stream_loop -1 -fflags +genpts "
            f"-i /videos/{file_video_name} "
            f"-map 0:v:0 -an -c:v copy "
            f"{rtsp_tail}"
        )

    base = (
        f"ffmpeg -readrate 1 -stream_loop -1 -fflags +genpts -i /videos/{file_video_name} "
        f"-map 0:v:0 -an "
    )
    if use_gpu:
        print(f'Creating FFMPEG Command Using GPU: {file_video_name}')
        return (
            base
            + "-c:v h264_nvenc -preset p4 -tune ll -pix_fmt yuv420p "
            + "-g 50 -bf 0 -rc cbr -b:v 4M -maxrate 4M -bufsize 8M "
            + rtsp_tail
        )

    print(f'Creating FFMPEG Command Using CPU: {file_video_name}')
    return (
        base
        + "-c:v libx264 -preset veryfast -tune zerolatency -pix_fmt yuv420p "
        + "-g 50 -keyint_min 50 -sc_threshold 0 -bf 0 "
        + "-b:v 4M -maxrate 4M -bufsize 8M "
        + rtsp_tail
    )

def _is_ffmpeg_gpu_available(client, ffmpeg_image: str) -> bool:
    global _GPU_AVAILABLE_CACHE, _GPU_AVAILABLE_CACHE_TS

    now = time.time()
    if (
        _GPU_AVAILABLE_CACHE is not None
        and (now - _GPU_AVAILABLE_CACHE_TS) < FFMPEG_GPU_PROBE_CACHE_SECONDS
    ):
        return _GPU_AVAILABLE_CACHE

    gpu_available = False
    try:
        info = client.info() or {}
        runtimes = (info.get("Runtimes") or {})
        if "nvidia" not in runtimes:
            _GPU_AVAILABLE_CACHE = False
            _GPU_AVAILABLE_CACHE_TS = now
            return False

        # Run a tiny real encode to validate NVENC can initialize
        client.containers.run(
            ffmpeg_image,
            command=[
                "ffmpeg",
                "-hide_banner",
                "-v", "error",
                "-f", "lavfi",
                "-i", "color=c=black:s=1280x720:r=1",
                "-frames:v", "1",
                "-c:v", "h264_nvenc",
                "-f", "null",
                "-",
            ],
            remove=True,
            detach=False,
            stdout=True,
            stderr=True,
            network_mode="none",
            device_requests=[docker.types.DeviceRequest(count=-1, capabilities=[["gpu"]])],
            environment={"NVIDIA_DRIVER_CAPABILITIES": NVIDIA_DRIVER_CAPABILITIES},
        )
        gpu_available = True
    except Exception as e:
        print(f"GPU probe failed; falling back to CPU: {e}")
        gpu_available = False

    _GPU_AVAILABLE_CACHE = gpu_available
    _GPU_AVAILABLE_CACHE_TS = now
    return gpu_available

def parse_container_stream(container_name: str) -> Optional[Dict[str, Any]]:
    """
    Parse container name format: mediamtx-{stream_name}-{port}
    Returns {stream_name, port} or None.
    """
    if not container_name.startswith("mediamtx-"):
        return None
    rest = container_name[len("mediamtx-"):]
    if "-" not in rest:
        return None
    stream_name, port_str = rest.rsplit("-", 1)
    if not port_str.isdigit():
        return None
    return {"stream_name": stream_name, "port": int(port_str)}


def _container_port(container_name: str) -> Optional[int]:
    """
    Extract port from container name: mediamtx-{stream_name}-{port} or ffmpeg-{stream_name}-{port}.
    Returns port number or None.
    """
    if not (container_name.startswith("mediamtx-") or container_name.startswith("ffmpeg-")):
        return None
    if "-" not in container_name:
        return None
    _, port_str = container_name.rsplit("-", 1)
    return int(port_str) if port_str.isdigit() else None

@app.get("/health",
         summary="Health Check",
         description="Check the health status of the RTSP service and Docker connectivity",
         response_description="Service health information")
         
async def health_check() -> Dict:
    """
    Comprehensive health check endpoint that verifies:
    - API service status
    - Docker connectivity
    - Running RTSP containers
    - System resources
    """
    health_status = {
        "status": "healthy",
        "timestamp": datetime.now().isoformat(),
        "service": "RTSP Service API",
        "version": "1.0.0",
        "checks": {}
    }
    
    # Check Docker connectivity
    try:
        client = get_docker_client()
        docker_info = client.info()
        health_status["checks"]["docker"] = {
            "status": "healthy",
            "version": docker_info.get("ServerVersion", "unknown"),
            "containers_running": docker_info.get("ContainersRunning", 0),
            "containers_total": docker_info.get("Containers", 0)
        }
    except Exception as e:
        health_status["status"] = "unhealthy"
        health_status["checks"]["docker"] = {
            "status": "unhealthy",
            "error": str(e)
        }
    
    # Check running RTSP containers
    try:
        if "docker" in health_status["checks"] and health_status["checks"]["docker"]["status"] == "healthy":
            client = get_docker_client()
            mediamtx_containers = client.containers.list(filters={"name": "mediamtx-"})
            ffmpeg_containers = client.containers.list(filters={"name": "ffmpeg-"})
            
            active_streams = []
            for container in mediamtx_containers:
                stream_info = {
                    "container_name": container.name,
                    "status": container.status,
                    "created": container.attrs.get("Created", ""),
                    "ports": container.ports
                }
                active_streams.append(stream_info)
            
            health_status["checks"]["rtsp_streams"] = {
                "status": "healthy",
                "active_mediamtx_containers": len(mediamtx_containers),
                "active_ffmpeg_containers": len(ffmpeg_containers),
                "streams": active_streams
            }
    except Exception as e:
        health_status["checks"]["rtsp_streams"] = {
            "status": "error",
            "error": str(e)
        }
    
    # Check videos directory
    try:
        videos_path = VIDEOS_DIR
        if os.path.exists(videos_path):
            video_files = [f for f in os.listdir(videos_path) if f.endswith('.mp4')]
            health_status["checks"]["videos_directory"] = {
                "status": "healthy",
                "path": os.path.abspath(videos_path),
                "available_videos": len(video_files),
                "videos": video_files
            }
        else:
            health_status["status"] = "degraded"
            health_status["checks"]["videos_directory"] = {
                "status": "warning",
                "message": "Videos directory not found",
                "path": os.path.abspath(videos_path)
            }
    except Exception as e:
        health_status["checks"]["videos_directory"] = {
            "status": "error",
            "error": str(e)
        }
    
    # Check disk space for temp config files
    try:
        disk_usage = shutil.disk_usage("/tmp")
        free_gb = disk_usage.free / (1024**3)
        health_status["checks"]["disk_space"] = {
            "status": "healthy" if free_gb > 1.0 else "warning",
            "free_space_gb": round(free_gb, 2),
            "total_space_gb": round(disk_usage.total / (1024**3), 2)
        }
    except Exception as e:
        health_status["checks"]["disk_space"] = {
            "status": "error",
            "error": str(e)
        }
    
    # Set overall status based on critical checks
    if health_status["checks"].get("docker", {}).get("status") == "unhealthy":
        health_status["status"] = "unhealthy"
    elif any(check.get("status") == "warning" for check in health_status["checks"].values()):
        if health_status["status"] == "healthy":
            health_status["status"] = "degraded"
    
    return health_status

@app.get("/",
         summary="Service Status",
         description="Basic service status endpoint",
         response_description="Service status")
async def root() -> Dict:
    """
    Root endpoint that returns basic service information.
    """
    return {
        "service": "RTSP Service API",
        "version": "1.0.0",
        "status": "running",
        "timestamp": datetime.now().isoformat(),
        "endpoints": {
            "ui": "/app/",
            "health": "/health",
            "videos": "/videos",
            "videos_upload": "/videos/upload",
            "videos_delete": "/videos/{filename}",
            "streams": "/rtsp/streams",
            "deploy": "/rtsp/deploy/{file_video_name}",
            "stream_delete": "/rtsp/stream/{port}",
            "clean": "/rtsp/clean/{file_video_name}",
            "cleanup": "/rtsp/clean-all"
        }
    }

@app.get("/videos",
         summary="List Videos",
         description="List available MP4 videos from the videos directory",
         response_description="List of available video filenames")
async def list_videos() -> Dict[str, Any]:
    if not os.path.exists(VIDEOS_DIR):
        os.makedirs(VIDEOS_DIR, exist_ok=True)
    videos = sorted([f for f in os.listdir(VIDEOS_DIR) if f.lower().endswith(".mp4")])
    return {
        "videos": videos,
        "path": os.path.abspath(VIDEOS_DIR),
        "max_upload_bytes": MAX_UPLOAD_BYTES,
    }

@app.post("/videos/upload",
          summary="Upload Video",
          description="Upload an MP4 video to the videos directory (multipart/form-data)",
          response_description="Uploaded filename")
async def upload_video(file: UploadFile = File(...)) -> Dict[str, Any]:
    filename = sanitize_filename(file.filename or "")
    if not filename.lower().endswith(".mp4"):
        raise HTTPException(status_code=400, detail="Only MP4 files are supported")

    # Basic content-type check (best-effort; clients may omit/misreport)
    if file.content_type and file.content_type not in {"video/mp4", "application/octet-stream"}:
        raise HTTPException(status_code=400, detail=f"Unsupported content type: {file.content_type}")

    if not os.path.exists(VIDEOS_DIR):
        os.makedirs(VIDEOS_DIR, exist_ok=True)

    dest_path = os.path.join(VIDEOS_DIR, filename)
    tmp_path = dest_path + ".uploading"

    total = 0
    try:
        with open(tmp_path, "wb") as out:
            while True:
                chunk = await file.read(1024 * 1024)  # 1MB
                if not chunk:
                    break
                total += len(chunk)
                if total > MAX_UPLOAD_BYTES:
                    raise HTTPException(status_code=400, detail=f"File too large (max {MAX_UPLOAD_BYTES} bytes)")
                out.write(chunk)
        os.replace(tmp_path, dest_path)
    finally:
        try:
            await file.close()
        except Exception:
            pass
        # Best-effort cleanup if we errored before replace()
        if os.path.exists(tmp_path):
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    return {"filename": filename, "bytes": total}

@app.delete("/videos/{filename}",
            summary="Delete Video",
            description="Delete an MP4 video from the videos directory",
            response_description="Confirmation message")
async def delete_video(filename: str) -> Dict[str, Any]:
    # Treat the path parameter as a filename, not a filesystem path.
    filename = sanitize_filename(filename)
    if not filename.lower().endswith(".mp4"):
        raise HTTPException(status_code=400, detail="Only MP4 files are supported")

    dest_path = os.path.join(VIDEOS_DIR, filename)
    if not os.path.isfile(dest_path):
        raise HTTPException(status_code=404, detail=f"Video not found: {filename}")

    try:
        os.remove(dest_path)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Delete failed: {str(e)}")

    return {"message": f"Deleted {filename}", "filename": filename}

@app.get("/rtsp/streams",
         summary="List Deployed RTSP Streams",
         description="List currently deployed RTSP streams derived from running MediaMTX containers",
         response_description="Deployed streams")
async def list_streams(request: Request) -> Dict[str, Any]:
    server_host = resolve_server_host(request)
    client = get_docker_client()
    # Only list running containers so "deployed" = currently active (exited containers are not shown)
    mediamtx_containers = client.containers.list(all=False, filters={"name": "mediamtx-"})

    streams: List[Dict[str, Any]] = []
    for c in mediamtx_containers:
        parsed = parse_container_stream(c.name)
        if not parsed:
            continue
        stream_name = parsed["stream_name"]
        port = parsed["port"]
        labels = (c.labels or {})
        file_video_name = labels.get("rtsp.file_video_name")

        streams.append({
            "stream_name": stream_name,
            "file_video_name": file_video_name,
            "port": port,
            "codec": labels.get("rtsp.codec"),
            "rtsp_url": f"rtsp://{server_host}:{port}/{stream_name}",
            "hls_url": f"http://{server_host}:{port + 200}/{stream_name}",
            "api_port": port + 1000,
            "container_name": c.name,
            "status": c.status,
            "created": c.attrs.get("Created", ""),
        })

    # Most recent first (created is ISO string)
    streams.sort(key=lambda s: s.get("created", ""), reverse=True)
    return {"streams": streams, "count": len(streams)}

@app.post("/rtsp/deploy/{file_video_name}",
          summary="Deploy RTSP Stream",
          description="Deploy an RTSP stream for the specified MP4 video file using MediaMTX and FFmpeg",
          response_description="Port number where RTSP stream is available")
async def deploy_rtsp(
    request: Request,
    file_video_name: str,
    port: Optional[int] = None,
    codec: str = "copy",
) -> Dict[str, Any]:
    server_host = resolve_server_host(request)
    # Treat the path parameter as a filename, not a filesystem path.
    file_video_name = sanitize_filename(file_video_name)
    if not file_video_name.lower().endswith(".mp4"):
        raise HTTPException(status_code=400, detail="Only MP4 files are supported")

    video_path = os.path.join(VIDEOS_DIR, file_video_name)

    if not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail="Video file not found")

    codec = (codec or "copy").strip().lower()
    if codec not in ("copy", "gpu", "cpu", "auto"):
        raise HTTPException(
            status_code=400,
            detail="codec must be one of: copy, gpu, cpu, auto",
        )

    # Use provided port or find a free port
    if port is not None:
        if port < 1 or port > 65535:
            raise HTTPException(status_code=400, detail="Port must be between 1 and 65535")
        if not is_port_available(port):
            raise HTTPException(status_code=400, detail=f"Port {port} is already in use")
    else:
        port = find_free_port()
    stream_name = file_video_name.replace('.mp4', '').replace(' ', '_').replace('-', '_')
    mediamtx_container_name = f"mediamtx-{stream_name}-{port}"
    ffmpeg_container_name = f"ffmpeg-{stream_name}-{port}"

    try:
        client = get_docker_client()
        # IMPORTANT: Docker bind mounts are resolved on the Docker host, but this
        # code runs inside a container. We therefore cannot reliably check the
        # existence of the *host* path here. Instead, we:
        #  - use HOST_VIDEOS_DIR when provided (assumed to be a valid host path)
        #  - fall back to the container's VIDEOS_DIR path (for non-Docker setups)
        docker_videos_dir = HOST_VIDEOS_DIR or os.path.abspath(VIDEOS_DIR)

        print(f'Deploying RTSP stream for {file_video_name} on port {port}')

        mediamtx_container = client.containers.run(
            "bluenviron/mediamtx:latest",
            name=mediamtx_container_name,
            network_mode="host",
            environment={
                "MTX_API": "yes",
                "MTX_APIADDRESS": f"0.0.0.0:{port + 1000}",
                "MTX_RTSPADDRESS": f"0.0.0.0:{port}",
                "MTX_RTMPADDRESS": f"0.0.0.0:{port + 100}",
                "MTX_HLSADDRESS": f"0.0.0.0:{port + 200}",
                "MTX_WEBRTCADDRESS": f"0.0.0.0:{port + 300}",
                "MTX_WEBRTCLOCALUDPADDRESS": f"0.0.0.0:{port + 400}",
                # SRT (:8890) and MoQ (:8892) listen on fixed default ports that are
                # NOT offset per-stream. With network_mode=host, concurrent streams
                # collide on these and mediamtx exits ("bind: address already in use").
                # We don't use SRT/MoQ, so disable them.
                "MTX_SRT": "no",
                "MTX_MOQ": "no",
                "MTX_PROTOCOLS": "tcp",
                "MTX_WRITEQUEUESIZE": "32768",
                "MTX_READBUFFERCOUNT": "4096",
            },
            labels={
                "rtsp.stream_name": stream_name,
                "rtsp.port": str(port),
                "rtsp.file_video_name": file_video_name,
                "rtsp.codec": codec,
            },
            detach=True,
            remove=False
        )

        print(f'MediaMTX Container: {mediamtx_container}')

        # Wait a moment for MediaMTX to start
        time.sleep(3)

        # Start FFmpeg container to stream the video to MediaMTX.
        # Determine encoder: copy = remux only; auto = GPU if available else CPU; gpu/cpu = explicit.
        if codec == "copy":
            use_gpu = False
            encoder_label = "copy"
        elif codec == "gpu":
            use_gpu = True
            encoder_label = "h264_nvenc"
        elif codec == "cpu":
            use_gpu = False
            encoder_label = "libx264"
        else:  # auto
            use_gpu = FFMPEG_ENABLE_GPU and _is_ffmpeg_gpu_available(client, FFMPEG_IMAGE)
            encoder_label = "h264_nvenc" if use_gpu else "libx264"

        ffmpeg_command = _build_ffmpeg_command(
            file_video_name=file_video_name,
            mediamtx_host="127.0.0.1",
            port=port,
            stream_name=stream_name,
            codec=codec,
            use_gpu=use_gpu,
        )
        ffmpeg_run_kwargs: Dict[str, Any] = {
            "image": FFMPEG_IMAGE,
            "name": ffmpeg_container_name,
            "command": ffmpeg_command,
            "volumes": {docker_videos_dir: {'bind': '/videos', 'mode': 'ro'}},
            "network_mode": "host",
            "labels": {
                "rtsp.stream_name": stream_name,
                "rtsp.port": str(port),
                "rtsp.file_video_name": file_video_name,
                "rtsp.codec": codec,
                "rtsp.encoder": encoder_label,
            },
            "detach": True,
            "remove": False,
        }
        if use_gpu:
            ffmpeg_run_kwargs["device_requests"] = [
                docker.types.DeviceRequest(count=-1, capabilities=[["gpu"]])
            ]
            ffmpeg_run_kwargs["environment"] = {"NVIDIA_DRIVER_CAPABILITIES": NVIDIA_DRIVER_CAPABILITIES}

        print(f"FFmpeg encoder selected: {encoder_label}")
        ffmpeg_container = client.containers.run(**ffmpeg_run_kwargs)

        print(f'FFmpeg Container: {ffmpeg_container}')

        return {
            "port": port,
            "stream_name": stream_name,
            "codec": codec,
            "rtsp_url": f"rtsp://{server_host}:{port}/{stream_name}",
            "api_port": port + 1000,
            "hls_url": f"http://{server_host}:{port + 200}/{stream_name}",
        }

    except docker.errors.APIError as e:
        try:
            client.containers.get(mediamtx_container_name).remove(force=True)
        except Exception:
            pass
        try:
            client.containers.get(ffmpeg_container_name).remove(force=True)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Docker error: {str(e)}")
    except Exception as e:
        try:
            client.containers.get(mediamtx_container_name).remove(force=True)
        except Exception:
            pass
        try:
            client.containers.get(ffmpeg_container_name).remove(force=True)
        except Exception:
            pass
        raise HTTPException(status_code=500, detail=f"Deployment failed: {str(e)}")

@app.delete("/rtsp/stream/{port}",
           summary="Stop One RTSP Stream by Port",
           description="Stop and remove the single MediaMTX and FFmpeg deployment for the given port (use this when multiple streams use the same video file)",
           response_description="Confirmation message")
async def clean_rtsp_by_port(port: int) -> Dict[str, Any]:
    """
    Clean up the single RTSP deployment that uses this port.
    Use this to remove one of several streams that share the same video file.
    """
    if port < 1 or port > 65535:
        raise HTTPException(status_code=400, detail="Port must be between 1 and 65535")
    try:
        client = get_docker_client()
        mediamtx_all = client.containers.list(all=True, filters={"name": "mediamtx-"})
        ffmpeg_all = client.containers.list(all=True, filters={"name": "ffmpeg-"})
        to_remove = [
            c for c in mediamtx_all + ffmpeg_all
            if _container_port(c.name) == port
        ]
        cleaned_count = 0
        for container in to_remove:
            try:
                print(f"Removing container: {container.name}")
                container.stop()
                container.remove()
                cleaned_count += 1
            except Exception as e:
                print(f"Error removing container {container.name}: {e}")
        if cleaned_count == 0:
            raise HTTPException(
                status_code=404,
                detail=f"No RTSP stream found for port {port}",
            )
        return {
            "message": f"Stopped RTSP stream on port {port}",
            "port": port,
            "containers_cleaned": cleaned_count,
        }
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cleanup failed: {str(e)}")


@app.delete("/rtsp/clean/{file_video_name}",
           summary="Clean Specific RTSP Stream",
           description="Stop and remove MediaMTX and FFmpeg Docker containers for a specific video file",
           response_description="Confirmation message")
async def clean_rtsp(file_video_name: str) -> Dict[str, Any]:
    """
    Clean up RTSP stream resources (containers and networks) for a specific video file.
    The file_video_name should match the video file that was deployed.
    """
    try:
        print(f'Cleaning RTSP Request for {file_video_name}...')
        client = get_docker_client()

        # Treat the path parameter as a filename, not a filesystem path.
        file_video_name = sanitize_filename(file_video_name)
        
        # Convert file_video_name to stream_name (same logic as in deploy endpoint)
        stream_name = file_video_name.replace('.mp4', '').replace(' ', '_').replace('-', '_')
        
        # Find containers matching the stream_name pattern
        mediamtx_containers = client.containers.list(all=True, filters={"name": f"mediamtx-{stream_name}-"})
        ffmpeg_containers = client.containers.list(all=True, filters={"name": f"ffmpeg-{stream_name}-"})
        
        all_containers = mediamtx_containers + ffmpeg_containers
        
        cleaned_count = 0
        for container in all_containers:
            try:
                print(f'Removing Container: {container.name}')
                container.stop()
                container.remove()
                cleaned_count += 1
            except Exception as e:
                print(f'Error removing container {container.name}: {str(e)}')
                pass

        if cleaned_count == 0:
            raise HTTPException(
                status_code=404, 
                detail=f"No RTSP resources found for video file: {file_video_name}"
            )

        return {
            "message": f"Cleaned RTSP resources for {file_video_name}",
            "file_video_name": file_video_name,
            "stream_name": stream_name,
            "containers_cleaned": cleaned_count,
        }

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cleanup failed: {str(e)}")

@app.delete("/rtsp/clean-all",
           summary="Clean All RTSP Containers",
           description="Stop and remove all MediaMTX and FFmpeg Docker containers",
           response_description="Confirmation message")
async def clean_all_rtsp() -> Dict[str, Any]:
    try:
        print('Cleaning All RTSP Request...')
        client = get_docker_client()
        
        # Get both MediaMTX and FFmpeg containers
        mediamtx_containers = client.containers.list(all=True, filters={"name": "mediamtx-"})
        ffmpeg_containers = client.containers.list(all=True, filters={"name": "ffmpeg-"})
        
        all_containers = mediamtx_containers + ffmpeg_containers
        
        cleaned_count = 0
        for container in all_containers:
            try:
                print('Removing Container: ', container.name)
                container.stop()
                container.remove()
                cleaned_count += 1
            except:
                pass

        return {
            "message": f"Cleaned {cleaned_count} RTSP-related containers (MediaMTX, FFmpeg)",
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cleanup failed: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
