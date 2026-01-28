from fastapi import FastAPI, HTTPException
import docker
import socket
import os
import time
import shutil
from typing import Dict, List, Union, Any, Optional
from datetime import datetime
from dotenv import load_dotenv

# Load environment variables from .env file
load_dotenv()

# Get SERVER_IP from environment variable, default to localhost
SERVER_IP = os.getenv('SERVER_IP', 'localhost')

app = FastAPI(
    title="RTSP Service API",
    description="API for deploying RTSP streams from MP4 video files using Docker",
    version="1.0.0"
)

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
        videos_path = "./videos"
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
            "health": "/health",
            "deploy": "/rtsp/deploy/{file_video_name}",
            "clean": "/rtsp/clean/{file_video_name}",
            "cleanup": "/rtsp/clean-all"
        }
    }

@app.post("/rtsp/deploy/{file_video_name}",
          summary="Deploy RTSP Stream",
          description="Deploy an RTSP stream for the specified MP4 video file using MediaMTX and FFmpeg",
          response_description="Port number where RTSP stream is available")
async def deploy_rtsp(file_video_name: str, port: Optional[int] = None) -> Dict[str, Any]:
    video_path = f"./videos/{file_video_name}"

    if not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail="Video file not found")

    if not file_video_name.endswith('.mp4'):
        raise HTTPException(status_code=400, detail="Only MP4 files are supported")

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
        abs_videos_dir = os.path.abspath('./videos')

        print(f'Deploying RTSP stream for {file_video_name} on port {port}')

        # Create Docker network for container communication
        network_name = f"rtsp-network-{stream_name}-{port}"
        try:
            network = client.networks.create(network_name, driver="bridge")
        except docker.errors.APIError as e:
            if "already exists" in str(e):
                network = client.networks.get(network_name)
            else:
                raise

        # Start MediaMTX container with environment variables for configuration
        mediamtx_container = client.containers.run(
            "bluenviron/mediamtx:latest",
            name=mediamtx_container_name,
            ports={
                f'{port}/tcp': port,           # RTSP port
                f'{port + 100}/tcp': port + 100,  # RTMP port  
                f'{port + 200}/tcp': port + 200,  # HLS port
                f'{port + 300}/udp': port + 300,  # WebRTC port
                f'{port + 1000}/tcp': port + 1000  # API port
            },
            environment={
                "MTX_API": "yes",
                "MTX_APIADDRESS": f"0.0.0.0:{port + 1000}",
                "MTX_RTSPADDRESS": f"0.0.0.0:{port}",
                "MTX_RTMPADDRESS": f"0.0.0.0:{port + 100}",
                "MTX_HLSADDRESS": f"0.0.0.0:{port + 200}",
                "MTX_WEBRTCADDRESS": f"0.0.0.0:{port + 300}"
            },
            network=network_name,
            detach=True,
            remove=False
        )

        print(f'MediaMTX Container: {mediamtx_container}')

        # Wait a moment for MediaMTX to start
        time.sleep(3)

        # Start FFmpeg container to stream the video to MediaMTX
        ffmpeg_container = client.containers.run(
            "cr.cynapse.ai/iop/ffmpeg:latest",
            name=ffmpeg_container_name,
            command=f"ffmpeg -re -stream_loop -1 -i /videos/{file_video_name} -c copy -f rtsp rtsp://{mediamtx_container_name}:{port}/{stream_name}",
            volumes={abs_videos_dir: {'bind': '/videos', 'mode': 'ro'}},
            network=network_name,
            detach=True,
            remove=False
        )

        print(f'FFmpeg Container: {ffmpeg_container}')

        return {
            "port": port, 
            "stream_name": stream_name, 
            "rtsp_url": f"rtsp://{SERVER_IP}:{port}/{stream_name}",
            "api_port": port + 1000,
            "hls_url": f"http://{SERVER_IP}:{port + 200}/{stream_name}"
        }

    except docker.errors.APIError as e:
        # Clean up any created containers and network on error
        try:
            client.containers.get(mediamtx_container_name).remove(force=True)
        except:
            pass
        try:
            client.containers.get(ffmpeg_container_name).remove(force=True)
        except:
            pass
        try:
            client.networks.get(network_name).remove()
        except:
            pass
        raise HTTPException(status_code=500, detail=f"Docker error: {str(e)}")
    except Exception as e:
        # Clean up any created containers and network on error
        try:
            client.containers.get(mediamtx_container_name).remove(force=True)
        except:
            pass
        try:
            client.containers.get(ffmpeg_container_name).remove(force=True)
        except:
            pass
        try:
            client.networks.get(network_name).remove()
        except:
            pass
        raise HTTPException(status_code=500, detail=f"Deployment failed: {str(e)}")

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

        # Clean up RTSP networks matching the stream_name pattern
        networks_cleaned = 0
        try:
            networks = client.networks.list()
            network_prefix = f"rtsp-network-{stream_name}-"
            for network in networks:
                if network.name.startswith(network_prefix):
                    try:
                        print(f'Removing Network: {network.name}')
                        network.remove()
                        networks_cleaned += 1
                        print('Network Removed!')
                    except Exception as e:
                        print(f'Error removing network {network.name}: {str(e)}')
                        pass
        except Exception as e:
            print(f'Error listing networks: {str(e)}')
            pass

        if cleaned_count == 0 and networks_cleaned == 0:
            raise HTTPException(
                status_code=404, 
                detail=f"No RTSP resources found for video file: {file_video_name}"
            )

        return {
            "message": f"Cleaned RTSP resources for {file_video_name}",
            "file_video_name": file_video_name,
            "stream_name": stream_name,
            "containers_cleaned": cleaned_count,
            "networks_cleaned": networks_cleaned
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

        # Clean up RTSP networks
        networks_cleaned = 0
        try:
            networks = client.networks.list()
            for network in networks:
                if network.name.startswith("rtsp-network-"):
                    try:
                        print('Removing Network: ', network.name)
                        network.remove()
                        networks_cleaned += 1
                        print('Network Removed!')
                    except:
                        pass
        except:
            pass

        return {
            "message": f"Cleaned {cleaned_count} RTSP-related containers (MediaMTX, FFmpeg)",
            "networks_cleaned": networks_cleaned
        }

    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Cleanup failed: {str(e)}")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
