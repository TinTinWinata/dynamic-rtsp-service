# RTSP Service API

A Python FastAPI service for deploying RTSP streams from MP4 video files using Docker.

## Setup

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Ensure Docker is running

3. Place MP4 videos in the `./videos` directory

## Run

```bash
python main.py
```

API will be available at `http://localhost:8000`

## Endpoints

### Deploy RTSP Stream
```
POST /rtsp/deploy/{file-video-name}
```
- Deploys RTSP stream for the specified MP4 file
- Returns: `{"port": 12345}`
- RTSP URL: `rtsp://localhost:{port}/stream`

### Clean All RTSP Containers
```
DELETE /rtsp/clean-all
```
- Stops and removes all RTSP containers
- Returns: `{"message": "All RTSP containers cleaned"}`

## Example

```bash
# Deploy video.mp4
curl -X POST http://localhost:8000/rtsp/deploy/video.mp4

# Clean all containers
curl -X DELETE http://localhost:8000/rtsp/clean-all
```