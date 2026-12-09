import traceback
from urllib.parse import urlparse
from workers import Response, WorkerEntrypoint
from mcp_server import handle_mcp
from ms_oauth import handle_oauth_callback, handle_oauth_start
from settings_page import handle_guide, handle_settings

class Default(WorkerEntrypoint):

    async def fetch(self, request):
        
        path = urlparse(request.url).path
        if len(path) > 1:
            path = path.rstrip("/")

        try:
            if path == "/settings/guide":
                return await handle_guide(request, self.env)
            if path == "/settings":
                return await handle_settings(request, self.env)
 
            if path == "/oauth/start":
                return await handle_oauth_start(request, self.env)
 
            if path == "/oauth/callback":
                return await handle_oauth_callback(request, self.env)

            if path.startswith("/mcp/") or path == "/mcp":
                return await handle_mcp(request, self.env, path)

            if path == "/":
                return Response("email-mcp is running.", headers={"Content-Type": "text/plain; charset=utf-8"})
 
            return Response("Not found.", status=404)

        except Exception:
            print(traceback.format_exc())
            return Response("Internal error.", status=500)