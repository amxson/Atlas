"""Endpoint handlers for the Starlette fixture."""

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse

from app import services


async def health(request):
    """Return service liveness."""
    return JSONResponse({"status": "ok"})


async def status_endpoint(request):
    """Imperatively registered status check."""
    return JSONResponse({"ready": True})


async def list_items(request):
    """List or create catalog items."""
    return JSONResponse(services.fetch_items())


async def get_item(request):
    """Return a single item or raise 404."""
    item_id = int(request.path_params["item_id"])
    item = services.find_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item missing")
    return JSONResponse(item)


async def events_ws(websocket):
    """Stream lightweight event updates."""
    await websocket.accept()
    await websocket.close()
