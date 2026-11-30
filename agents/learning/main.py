from common.server import create_app, serve

app = create_app("learning")

if __name__ == "__main__":
    serve("learning")
