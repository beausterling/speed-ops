#!/bin/sh
# Sample DQ_SEND: reads the message on stdin and sends it with your own Telegram bot.
# Set TG_TOKEN and TG_CHAT in your environment (never commit them).
text=$(cat)
curl -s "https://api.telegram.org/bot${TG_TOKEN}/sendMessage" --data-urlencode "chat_id=${TG_CHAT}" --data-urlencode "text=${text}" >/dev/null
