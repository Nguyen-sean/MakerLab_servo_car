# websocket.py
# Helper for handling WebSocket frames.

import ustruct

class WebSocket:
    def __init__(self, stream):
        self.stream = stream
        self.buf = bytearray(128)

    def _read_frame(self):
        try:
            b1 = self.stream.read(1)
            if not b1:
                return None
            fin_op = b1[0]
            b2 = self.stream.read(1)
            if not b2:
                return None
            mask_len = b2[0]
            
            payload_len = mask_len & 0x7F
            if payload_len == 126:
                pl2 = self.stream.read(2)
                if not pl2: return None
                payload_len = ustruct.unpack('!H', pl2)[0]
            elif payload_len == 127:
                return None  # Not supported

            mask = None
            if mask_len & 0x80:
                mask = self.stream.read(4)
                if not mask: return None

            payload = self.stream.read(payload_len)
            if payload is None or len(payload) != payload_len:
                return None

            if mask:
                payload = bytes(c ^ mask[i % 4] for i, c in enumerate(payload))
            
            return payload
        except (OSError, IndexError):
            return None

    def receive(self):
        data = self._read_frame()
        if data:
            try:
                return data.decode('utf-8')
            except:
                return None
        return None

    def send(self, data):
        if not isinstance(data, bytes):
            data = data.encode('utf-8')
        length = len(data)
        header = bytearray(b'\x81')
        if length < 126:
            header.append(length)
        elif length < 65536:
            header.append(126)
            header.extend(ustruct.pack('!H', length))
        else:
            return False  # Not supported
        try:
            self.stream.write(header)
            self.stream.write(data)
            return True
        except OSError:
            return False

    def close(self):
        try:
            self.stream.close()
        except:
            pass
