from pathlib import Path
p=Path(r"D:\KB\english-robot-rag\alphamini-web\sdk\mini\channels\websocket_client.py")
s=p.read_text(encoding="utf-8")
needle='    async def send_msg(self, cmd, message: _message.Message, timeout) -> Any:\n'
insert='''    async def send_msg_response_cmd(self, cmd, response_cmd, message: _message.Message, timeout) -> Any:
        """Send a request whose firmware response uses a different command id."""
        if not self.alive:
            raise RuntimeError("no connection!")
        client = self._client
        identify = self.generate_id()
        packet = msg_utils.build_request_msg(cmd, send_serial=identify, request=message)
        future = asyncio.get_running_loop().create_future()
        handler = _CoroutineHandler(identify, future)
        self.register_msg_handler(response_cmd, handler)
        try:
            await client.send(msg_utils.base64_encode(packet.SerializeToString()))
            return await asyncio.wait_for(future, timeout)
        finally:
            try:
                self.unregister_msg_handler(response_cmd, handler)
            except Exception:
                pass

'''
if insert not in s:
    s=s.replace(needle,insert+needle)
p.write_text(s,encoding="utf-8")
