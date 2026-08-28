"""Точка входа для хостингов, которые запускают только main.py."""

import asyncio

from bot import logger, main

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except (KeyboardInterrupt, SystemExit):
        logger.info("Остановлено")
