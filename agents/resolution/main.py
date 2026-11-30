from common.server import create_app, serve

app = create_app("resolution")

if __name__ == "__main__":
    serve("resolution")
