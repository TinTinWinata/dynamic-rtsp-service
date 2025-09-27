# RTSP Service API Documentation

## Overview
API for deploying RTSP streams from MP4 video files using Docker containers with MediaMTX.

**Base URL:** `http://localhost:8000`

## Endpoints

### 1. Deploy RTSP Stream

**POST** `/rtsp/deploy/{file_video_name}`

Deploy an RTSP stream for the specified MP4 video file.

#### Parameters
- `file_video_name` (path parameter): Name of the MP4 video file (must end with `.mp4`)

#### Requirements
- Video file must exist in `./videos/` directory
- Only MP4 files are supported
- Docker must be running

#### Response
```json
{
  "port": 8555,
  "rtsp_url": "rtsp://localhost:8555/all"
}
```

#### Example Request
```bash
curl -X POST "http://localhost:8000/rtsp/deploy/sample.mp4"
```

#### Example Response
```json
{
  "port": 8555,
  "rtsp_url": "rtsp://localhost:8555/all"
}
```

#### Error Responses
- `404 Not Found`: Video file not found
- `400 Bad Request`: File is not MP4 format
- `500 Internal Server Error`: Docker error or deployment failure
- `503 Service Unavailable`: Docker is not available

---

### 2. Clean All RTSP Containers

**DELETE** `/rtsp/clean-all`

Stop and remove all RTSP Docker containers and clean up temporary config files.

#### Response
```json
{
  "message": "All RTSP containers and config files cleaned"
}
```

#### Example Request
```bash
curl -X DELETE "http://localhost:8000/rtsp/clean-all"
```

#### Example Response
```json
{
  "message": "All RTSP containers and config files cleaned"
}
```

#### Error Responses
- `500 Internal Server Error`: Cleanup failed

---

## Usage Flow

1. **Prepare video file**: Place your MP4 video file in the `./videos/` directory
2. **Deploy stream**: Call the deploy endpoint with your video filename
3. **Use RTSP URL**: Use the returned RTSP URL in your media player or application
4. **Clean up**: Call the clean-all endpoint when done to remove containers

## Example Usage

```bash
# 1. Deploy RTSP stream for video.mp4
curl -X POST "http://localhost:8000/rtsp/deploy/video.mp4"

# Response:
# {
#   "port": 8555,
#   "rtsp_url": "rtsp://localhost:8555/all"
# }

# 2. Test the RTSP stream with ffplay
ffplay rtsp://localhost:8555/all

# 3. Clean up when done
curl -X DELETE "http://localhost:8000/rtsp/clean-all"
```

## Technical Details

- **Docker Image**: `bluenviron/mediamtx:latest`
- **Container Naming**: `rtsp-{filename}-{port}`
- **Port Allocation**: Automatically finds available ports
- **Video Mount**: Videos are mounted read-only to `/video.mp4` in container
- **Configuration**: Temporary MediaMTX config files created in `/tmp/`
- **Stream Looping**: Videos loop continuously (`sourceLoop: yes`)