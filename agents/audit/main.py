from common.server import create_app, serve

app = create_app("audit")

if __name__ == "__main__":
    serve("audit")
