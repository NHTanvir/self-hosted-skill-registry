# How do I put the registry behind HTTPS?

The registry speaks plain HTTP. Run it on localhost or a private interface and let a reverse proxy add TLS.

Caddy (certificates are automatic):

```
skills.example.com {
    reverse_proxy 127.0.0.1:8080
    request_body {
        max_size 11MB
    }
}
```

nginx:

```
server {
    listen 443 ssl;
    server_name skills.example.com;
    ssl_certificate     /etc/ssl/skills.crt;
    ssl_certificate_key /etc/ssl/skills.key;
    client_max_body_size 11m;
    location / {
        proxy_pass http://127.0.0.1:8080;
        proxy_set_header Host $host;
    }
}
```

Use `--private` unless the registry is only reachable on a trusted network.
