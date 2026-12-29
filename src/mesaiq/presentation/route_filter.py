"""Close the routes of Gradio that the page does not use."""

from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Receive, Scope, Send

# Seen in the browser while using the page. Gradio also has upload, file, proxy, direct call,
# monitoring and other routes: being a list of what is open, new ones start closed.
_OPEN_PATHS = frozenset(
    {
        ("GET", "/"),
        ("GET", "/theme.css"),
        ("GET", "/static/js/iframeResizer.contentWindow.min.js"),
        ("GET", "/gradio_api/queue/data"),
        ("POST", "/gradio_api/queue/join"),
    }
)
_OPEN_PREFIX = "/assets/"  # scripts and styles of Gradio itself


class OnlyUsedRoutes:
    """Answer 404 to everything else. Runs inside the Gradio application only."""

    def __init__(self, app: ASGIApp) -> None:
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan" or _is_open(scope):
            await self._app(scope, receive, send)
            return
        if scope["type"] == "http":
            await PlainTextResponse("Not Found", status_code=404)(scope, receive, send)


def _is_open(scope: Scope) -> bool:
    if scope["type"] != "http":
        return False
    path = scope["path"].removeprefix(scope.get("root_path", ""))
    method = scope["method"]
    return (method, path) in _OPEN_PATHS or (method == "GET" and path.startswith(_OPEN_PREFIX))
