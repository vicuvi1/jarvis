/* The ticket asks whose call it is. */
async function openCallSocket() {
  closeCallSocket();
  const mine = call.id;
  try {
    const { ticket } = await (await post("/api/call/ticket", {})).json();
    if (!ticket || call.id !== mine) return;
    const ws = new WebSocket(`/api/call/ws?ticket=${ticket}`);
    call.ws = ws;
  } catch { /* no socket */ }
}

function closeCallSocket() {
  call.ws = null;
}
