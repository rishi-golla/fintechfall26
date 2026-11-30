from common.server import create_app, serve

app = create_app("critic")

if __name__ == "__main__":
    serve("critic")
