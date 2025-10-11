# RTSP Service API

A Python FastAPI service for deploying RTSP streams from MP4 video files using Docker. This service allows you to easily stream MP4 videos as RTSP feeds with automatic port management and container orchestration.

## Features

- 🚀 **Easy Deployment**: Deploy RTSP streams with a single API call
- 🐳 **Docker Integration**: Uses MediaMTX and FFmpeg containers for reliable streaming
- 🔧 **Automatic Port Management**: Finds free ports automatically
- 📊 **Health Monitoring**: Comprehensive health check endpoints
- 🌐 **Multiple Protocols**: Supports RTSP, RTMP, HLS, and WebRTC
- ⚙️ **Configurable**: Environment-based configuration

## Quick Start

### Prerequisites

- Python 3.8+
- Docker and Docker Compose
- Git

### Installation

1. **Clone the repository**:
```bash
git clone https://github.com/yourusername/rtsp-service.git
cd rtsp-service
```

2. **Install dependencies**:
```bash
pip install -r requirements.txt
```

3. **Configure environment**:
```bash
cp .env.example .env
# Edit .env file with your server IP if needed
```

4. **Ensure Docker is running**

5. **Place MP4 videos in the `./videos` directory**

### Running the Service

```bash
python main.py
```

The API will be available at `http://localhost:8000`

### Using Docker Compose

```bash
docker-compose up -d
```

## API Documentation

### Core Endpoints

#### Deploy RTSP Stream
```
POST /rtsp/deploy/{file-video-name}
```
- Deploys RTSP stream for the specified MP4 file
- Returns: `{"port": 12345, "stream_name": "video", "rtsp_url": "rtsp://localhost:12345/video"}`
- RTSP URL: `rtsp://{SERVER_IP}:{port}/{stream_name}`

#### Clean All RTSP Containers
```
DELETE /rtsp/clean-all
```
- Stops and removes all RTSP containers and networks
- Returns: `{"message": "Cleaned X RTSP-related containers", "networks_cleaned": Y}`

#### Health Check
```
GET /health
```
- Comprehensive health check including Docker status, active streams, and system resources
- Returns detailed status information

#### Service Status
```
GET /
```
- Basic service information and available endpoints

### Example Usage

```bash
# Deploy video.mp4
curl -X POST http://localhost:8000/rtsp/deploy/video.mp4

# Check health
curl http://localhost:8000/health

# Clean all containers
curl -X DELETE http://localhost:8000/rtsp/clean-all
```

## Configuration

### Environment Variables

Create a `.env` file based on `.env.example`:

```bash
# Server IP address for RTSP streams
SERVER_IP=localhost
```

### Docker Configuration

The service uses:
- **MediaMTX**: RTSP server with multiple protocol support
- **FFmpeg**: Video streaming and transcoding
- **Custom Networks**: Isolated networking for each stream

## Contributing

We welcome contributions to the RTSP Service API! Please follow these guidelines to contribute effectively.

### Getting Started

1. **Fork the repository** on GitHub
2. **Clone your fork** locally:
```bash
git clone https://github.com/yourusername/rtsp-service.git
cd rtsp-service
```

3. **Create a new branch** for your feature or bugfix:
```bash
git checkout -b feature/your-feature-name
# or
git checkout -b bugfix/your-bugfix-name
```

4. **Set up the development environment**:
```bash
pip install -r requirements.txt
cp .env.example .env
```

### Development Guidelines

#### Code Style
- Follow PEP 8 Python style guidelines
- Use meaningful variable and function names
- Add docstrings to functions and classes
- Keep functions focused and small

#### Testing
- Test your changes thoroughly
- Ensure Docker containers start and stop correctly
- Test with different video formats and sizes
- Verify API endpoints return expected responses

#### Commit Messages
Use clear, descriptive commit messages:
```bash
git commit -m "feat: add support for WebRTC streaming"
git commit -m "fix: resolve port conflict issue"
git commit -m "docs: update API documentation"
```

### Pull Request Process

1. **Ensure your code works**:
   - Test locally with different video files
   - Verify all API endpoints function correctly
   - Check that containers clean up properly

2. **Update documentation** if needed:
   - Update README.md for new features
   - Add/update API documentation
   - Update .env.example if new environment variables are added

3. **Create a Pull Request**:
   - Provide a clear description of your changes
   - Reference any related issues
   - Include screenshots or examples if applicable

4. **Respond to feedback**:
   - Address review comments promptly
   - Make requested changes
   - Test changes after modifications

### Types of Contributions

We welcome various types of contributions:

#### 🐛 Bug Fixes
- Fix issues with container management
- Resolve port conflicts
- Fix API response formatting
- Improve error handling

#### ✨ New Features
- Add support for new video formats
- Implement authentication/authorization
- Add stream quality controls
- Create web interface for stream management

#### 📚 Documentation
- Improve API documentation
- Add usage examples
- Create video tutorials
- Translate documentation

#### 🔧 Infrastructure
- Improve Docker configuration
- Add CI/CD pipelines
- Enhance monitoring and logging
- Optimize performance

### Issue Reporting

When reporting issues, please include:

1. **Environment details**:
   - OS and version
   - Python version
   - Docker version
   - Service version

2. **Steps to reproduce**:
   - Clear, numbered steps
   - Sample video file (if applicable)
   - Expected vs actual behavior

3. **Logs and error messages**:
   - Full error tracebacks
   - Docker container logs
   - API response details

### Code of Conduct

- Be respectful and inclusive
- Focus on constructive feedback
- Help others learn and grow
- Follow the golden rule: treat others as you want to be treated

### Getting Help

- 📖 Check the [API Documentation](API.md)
- 🐛 Search existing [Issues](https://github.com/yourusername/rtsp-service/issues)
- 💬 Start a [Discussion](https://github.com/yourusername/rtsp-service/discussions)
- 📧 Contact maintainers for sensitive issues

## License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## Security Considerations

### 🔒 **Security Features**
- **No hardcoded secrets**: All sensitive configuration uses environment variables
- **Container isolation**: Each stream runs in isolated Docker networks
- **Read-only volumes**: Video files are mounted as read-only in containers
- **No authentication**: Currently open API (consider adding auth for production)

### ⚠️ **Security Notes**
- **Docker socket access**: Service requires Docker socket access for container management
- **Privileged containers**: Required for Docker-in-Docker functionality
- **Open ports**: Service exposes multiple ports for streaming protocols
- **No input validation**: Video file names are used directly in Docker commands

### 🛡️ **Production Security Recommendations**
- Add API authentication/authorization
- Implement rate limiting
- Add input validation and sanitization
- Use HTTPS for API endpoints
- Consider network segmentation
- Monitor container resource usage
- Implement audit logging

## Acknowledgments

- [MediaMTX](https://github.com/bluenviron/mediamtx) for the excellent RTSP server
- [FFmpeg](https://ffmpeg.org/) for video processing capabilities
- [FastAPI](https://fastapi.tiangolo.com/) for the web framework
- [Docker](https://www.docker.com/) for containerization