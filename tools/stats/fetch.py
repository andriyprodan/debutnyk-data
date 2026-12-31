#!/usr/bin/env python3
"""Качає великий файл у стандартний вивід і сам продовжує після обриву.

    fetch.py URL [скільки гігабайтів узяти] [скільки хвилин качати]

Lichess віддає близько 1 МБ/с, а завдання GitHub живе до 6 годин, тому час обмежено.
"""
import sys
import time
import urllib.request

url, limit = sys.argv[1], int(float(sys.argv[2]) * 1e9) if len(sys.argv) > 2 else None
stop = time.monotonic() + (float(sys.argv[3]) * 60 if len(sys.argv) > 3 else 1e9)
done = tries = 0
size = None
while (size is None or done < size) and (limit is None or done < limit) and time.monotonic() < stop:
    try:
        request = urllib.request.Request(url, headers={"Range": f"bytes={done}-", "User-Agent": "debutnyk-data"})
        with urllib.request.urlopen(request, timeout=60) as answer:
            if done and answer.status != 206:
                sys.exit("сервер не вміє продовжувати")
            size = done + int(answer.headers["Content-Length"])
            while block := answer.read(1 << 20):
                sys.stdout.buffer.write(block)
                done += len(block)
                tries = 0
                if limit and done >= limit or time.monotonic() > stop:
                    break
    except BrokenPipeError:
        break
    except OSError as error:
        tries += 1
        print(f"обрив на {done >> 20} МБ: {error}", file=sys.stderr)
        if tries > 20:
            raise
        time.sleep(min(60, 3 * tries))
print(f"завантажено {done >> 20} МБ з {(size or 0) >> 20}", file=sys.stderr)
