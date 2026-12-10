from fastapi import Response

from app.services.exports import ExportFile


def download(file: ExportFile) -> Response:
    # The name is built by the server from a checked stem, so it needs no escaping.
    return Response(
        content=file.content,
        media_type=file.content_type,
        headers={"Content-Disposition": f'attachment; filename="{file.filename}"'},
    )
