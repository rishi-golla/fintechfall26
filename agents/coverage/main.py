from common.server import create_app, serve

app = create_app("coverage")

if __name__ == "__main__":
    serve("coverage")
