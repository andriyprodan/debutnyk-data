#!/usr/bin/env python3
"""Качає великий файл у стандартний вивід і сам продовжує після обриву.

    fetch.py URL [скільки гігабайтів узяти]
"""
import sys
import time
import urllib.request

url, limit = sys.argv[1], int(float(sys.argv[2]) * 1e9) if len(sys.argv) > 2 else None
done = tries = 0
size = None
while (size is None or done < size) and (limit is None or done < limit):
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
                if limit and done >= limit:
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
