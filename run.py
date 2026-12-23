import uvicorn
from backend.config import load_settings


def main() -> None:
    settings = load_settings()
    print(f"WorldPulse starting at http://{settings.host}:{settings.port}")
    uvicorn.run(
        "backend.main:app",
        host=settings.host,
        port=settings.port,
        reload=False,
    )


if __name__ == "__main__":
    main()
