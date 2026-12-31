import httpx
from supabase import Client, ClientOptions, create_client

from config import settings

# PostgREST's built-in HTTP client enables HTTP/2. Use HTTP/1.1 for the
# shared sync client to avoid Cloudflare HTTP/2 stream resets observed in
# local runs; reads still have bounded retries in deps._read_with_retry.
supabase_http_client = httpx.Client(http2=False, timeout=httpx.Timeout(30.0))

# Service-role client: bypasses RLS entirely. Every authorization
# check that RLS would normally do for a logged-in user, THIS
# client skips — so every route that uses it must check permissions
# itself in Python before touching the database. See deps.py.
supabase: Client = create_client(
    settings.supabase_url,
    settings.supabase_service_role_key,
    options=ClientOptions(httpx_client=supabase_http_client),
)
