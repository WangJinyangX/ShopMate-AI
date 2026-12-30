# Internal protocol acceptance helper, never a production image.
FROM axllent/mailpit@sha256:1f1a10999bb1ff72519f4d2693b1e08d878dd90f3beeb6abb5ecf1889f960721
RUN apk --timeout 60 add --no-cache --upgrade busybox=1.38.0-r13 busybox-binsh=1.38.0-r13 ssl_client=1.38.0-r13 \
    && ln -sf /mailpit /usr/local/bin/sendmail \
    && ln -sf /mailpit /usr/sbin/sendmail
