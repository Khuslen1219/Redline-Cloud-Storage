# Redline Cloud Storage

Cloud project — Ganbayar Khuslen (202339448).

A monolithic Python web application for private file storage, packaged as a Docker image. The app supports account registration, authentication, file upload/download/deletion, per-user isolation, a 250 MiB quota, a 50 MiB per-file limit, storage metrics, and a health endpoint. NGINX forwards requests to one or more identical app containers. SQLite and uploaded files live in a named Docker volume, shared by app replicas on the same Docker host.






