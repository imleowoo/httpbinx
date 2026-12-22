"""Dynamic Data"""

import asyncio
import base64
import binascii
import math
import random
import uuid

from fastapi import APIRouter, Path, Query
from fastapi.responses import PlainTextResponse
from starlette import status
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, Response, StreamingResponse

from httpbinx.constants import AWESOME_BASE64ENCODED
from httpbinx.helpers import to_request_info
from httpbinx.schemas import RequestInfo

router = APIRouter(tags=['Dynamic data'])

# Upper bound on the number of chunks /drip yields so large payloads keep a
# meaningful pause between chunks instead of sleeping once per byte.
DRIP_MAX_CHUNKS = 100


class OctetStreamResponse(Response):
    """set response headers Content-Type: application/octet-stream"""

    media_type = 'application/octet-stream'


@router.get(
    '/base64/{value}',
    response_class=PlainTextResponse,
    summary='Decodes base64url-encoded string.',
    response_description='Decoded base64 content.',
)
async def decode_base64(
    value: str = Path(
        ...,
        title='base64-encoded string',
        # examples=[AWESOME_BASE64ENCODED],
        openapi_examples={'awesome': {'summary': 'A awesome base64 string', 'value': AWESOME_BASE64ENCODED}},
    ),
):
    encoded: bytes = value.encode('utf-8')
    try:
        decoded = base64.urlsafe_b64decode(encoded).decode('utf-8')
        return PlainTextResponse(content=decoded)
    except binascii.Error as err:
        return PlainTextResponse(
            content=f'Incorrect Base64 data: {value}, err_msg: {err}', status_code=status.HTTP_400_BAD_REQUEST
        )


@router.get(
    '/bytes/{n}',
    response_class=OctetStreamResponse,
    summary='Returns n random bytes generated with given seed',
    response_description='A delayed response.',
)
async def random_bytes(
    n: int = Path(..., title='binary file size', gt=0, lt=100 * 1024),  # set 100KB limit
    seed: int = Query(None, title='random seed', description='Initialize the random number generator'),
):
    # Use a private generator so seeding does not leak into the shared module
    # state (which would make unrelated requests order-dependent).
    # Note: can't just use os.urandom here because it ignores the seed.
    rng = random.Random(seed)
    content = bytes(rng.randint(0, 255) for _ in range(n))
    return OctetStreamResponse(content=content)  # TODO use StreamingResponse


@router.get(
    '/delay/{delay}',
    response_model=RequestInfo,
    summary='Returns a delayed response (max of 10 seconds).',
    response_description='A delayed response.',
)
@router.post(
    '/delay/{delay}',
    response_model=RequestInfo,
    summary='Returns a delayed response (max of 10 seconds).',
    response_description='A delayed response.',
)
@router.put(
    '/delay/{delay}',
    response_model=RequestInfo,
    summary='Returns a delayed response (max of 10 seconds).',
    response_description='A delayed response.',
)
@router.delete(
    '/delay/{delay}',
    response_model=RequestInfo,
    summary='Returns a delayed response (max of 10 seconds).',
    response_description='A delayed response.',
)
@router.patch(
    '/delay/{delay}',
    response_model=RequestInfo,
    summary='Returns a delayed response (max of 10 seconds).',
    response_description='A delayed response.',
)
async def delay_response(*, delay: float = Path(..., ge=0, le=10, description='delay seconds'), request: Request):
    await asyncio.sleep(delay)
    return await to_request_info(request)


@router.get(
    '/drip',
    response_class=StreamingResponse,
    summary='Drips data over a duration after an optional initial delay.',
    response_description='A dripped response.',
)
async def drip(
    duration: float = Query(default=2, description='The amount of time (in seconds) over which to drip the response'),
    numbytes: int = Query(
        default=10,
        gt=0,
        lt=10 * 1024 * 1024,  # set 10MB limit
        description='The number of bytes to respond with',
    ),
    code: int = Query(default=200, title='response code', description='The response code that will be returned'),
    delay: float = Query(default=2, ge=0, description='The amount of time (in seconds) to delay before responding'),
):
    await asyncio.sleep(delay)
    # Drip in chunks so large `numbytes` do not turn into a burst of zero-length
    # sleeps. The whole payload is paced over `duration` regardless of `numbytes`.
    chunk_size = max(1, math.ceil(numbytes / DRIP_MAX_CHUNKS))
    num_chunks = math.ceil(numbytes / chunk_size)
    # Number of seconds to pause during each data generation
    pause = duration / num_chunks

    async def generate_content():
        remaining = numbytes
        while remaining > 0:
            chunk = min(chunk_size, remaining)
            remaining -= chunk
            yield b'*' * chunk
            await asyncio.sleep(pause)

    return StreamingResponse(content=generate_content(), media_type='application/octet-stream', status_code=code)


@router.get(
    '/links/{n}/{offset}',
    summary='Generate a page containing n links to other pages which do the same.',
    response_class=HTMLResponse,
    response_description='HTML links.',
)
async def link_page(
    *,
    n: int = Path(
        ...,
        ge=1,
        le=200,  # limit to between 1 and 200 links
        description='Number of links',
    ),
    offset: int = Path(..., ge=0),
):
    html = """
    <!DOCTYPE html>
    <html lang="en">
    <head><title>Links</title></head>
    <body>{body}</body>
    </html>
    """
    body = ''
    link = '<a href="{href}">{text}</a> '
    for i in range(n):
        if i == offset:
            body += f'{i} '
        else:
            body += link.format(
                href=f'/links/{n}/{i}',  # TODO how to use router.url_path_for?
                text=i,
            )
    return HTMLResponse(content=html.format(body=body))


@router.get(
    '/range/{numbytes}',
    summary='Streams numbytes bytes and honours the HTTP Range header.',
    response_class=StreamingResponse,
    response_description='Streaming Bytes',
)
async def range_request(
    request: Request,
    numbytes: int = Path(..., ge=1, le=100 * 1024, description='number of bytes must be in the range (0, 102400]'),
):
    data = b'*' * numbytes
    headers = {'Accept-Ranges': 'bytes'}
    range_header = request.headers.get('range')
    if range_header is None:
        return Response(
            content=data,
            media_type='application/octet-stream',
            headers={**headers, 'Content-Length': str(numbytes)},
        )
    if not range_header.startswith('bytes='):
        return PlainTextResponse(content='Invalid Range header', status_code=status.HTTP_400_BAD_REQUEST)
    range_spec = range_header[len('bytes=') :]
    if ',' in range_spec:
        return PlainTextResponse(content='Multiple ranges not supported', status_code=status.HTTP_400_BAD_REQUEST)
    start_text, sep, end_text = range_spec.partition('-')
    if not sep:
        return PlainTextResponse(content='Invalid Range header', status_code=status.HTTP_400_BAD_REQUEST)
    try:
        if start_text == '':
            # Suffix range: the last N bytes of the response.
            suffix_length = int(end_text)
            if suffix_length <= 0:
                raise ValueError('empty suffix range')
            start = max(0, numbytes - suffix_length)
            end = numbytes - 1
        else:
            start = int(start_text)
            if end_text == '':
                end = numbytes - 1
            else:
                end = min(int(end_text), numbytes - 1)
    except ValueError:
        return PlainTextResponse(content='Invalid Range header', status_code=status.HTTP_400_BAD_REQUEST)
    if start < 0 or start >= numbytes or start > end:
        return Response(
            content='Range not satisfiable',
            status_code=status.HTTP_416_REQUESTED_RANGE_NOT_SATISFIABLE,
            headers={**headers, 'Content-Range': f'bytes */{numbytes}'},
        )
    body = data[start : end + 1]
    return Response(
        content=body,
        status_code=status.HTTP_206_PARTIAL_CONTENT,
        media_type='application/octet-stream',
        headers={**headers, 'Content-Range': f'bytes {start}-{end}/{numbytes}', 'Content-Length': str(len(body))},
    )


@router.get(
    '/stream-bytes/{n}',
    summary='Streams n random bytes generated with given seed, at given chunk size per packet.',
    response_class=StreamingResponse,
    response_description='Streaming Bytes',
)
async def stream_random_bytes(
    n: int = Path(
        ...,
        ge=1,
        le=100 * 1024,  # set 100KB limit
        description='Streams n random bytes generated',
    ),
    seed: int = Query(default=None, ge=0),
    chunk_size: int = Query(default=10 * 1024, ge=1, le=10 * 1024),
):
    # Use a private generator so seeding does not leak into the shared module
    # state (which would make unrelated requests order-dependent).
    rng = random.Random(seed)

    def generate_bytes():
        chunks = bytearray()
        for i in range(n):
            chunks.append(rng.randint(0, 255))
            if len(chunks) == chunk_size:
                yield bytes(chunks)
                chunks.clear()
        if chunks:
            yield bytes(chunks)

    return StreamingResponse(content=generate_bytes(), media_type='application/octet-stream')


@router.get('/uuid', response_class=JSONResponse, summary='Return a UUID4.', response_description='A UUID4.')
async def get_uuid4():
    out = {'uuid': str(uuid.uuid4())}
    return JSONResponse(content=out)
