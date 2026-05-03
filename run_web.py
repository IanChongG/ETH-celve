"""Single-command entry point: python run_web.py [--host 127.0.0.1] [--port 8000]"""
import argparse
import uvicorn


def main():
    parser = argparse.ArgumentParser(description="ETH Trading Bot Web App")
    parser.add_argument("--host", default="127.0.0.1", help="Bind address")
    parser.add_argument("--port", type=int, default=8000, help="Bind port")
    parser.add_argument("--reload", action="store_true", help="Enable auto-reload (dev)")
    args = parser.parse_args()

    print("\n  ETH Trading Bot Web App")
    print(f"  http://{args.host}:{args.port}\n")

    uvicorn.run(
        "web.app:create_app",
        host=args.host,
        port=args.port,
        reload=args.reload,
        factory=True,
        log_level="info",
    )


if __name__ == "__main__":
    main()
