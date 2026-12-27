/* As on 7f1579a: a ticket that comes late opens a socket in whatever call is on then. */
async function openCallSocket() {
  closeCallSocket();
  try {
    const { ticket } = await (await post("/api/call/ticket", {})).json();
    if (!ticket || !call.on || call.ws) return;
    const ws = new WebSocket(`/api/call/ws?ticket=${ticket}`);
    call.ws = ws;
  } catch { /* no socket */ }
}

function closeCallSocket() {
  call.ws = null;
}
