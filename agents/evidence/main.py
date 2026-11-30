from common.server import create_app, serve

app = create_app("evidence")

if __name__ == "__main__":
    serve("evidence")
