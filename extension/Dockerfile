FROM --platform=$BUILDPLATFORM node:20-slim AS frontend-builder

WORKDIR /frontend
COPY frontend/package.json ./
RUN npm install
COPY frontend/ ./
RUN npm run build

FROM python:3.11-slim-bookworm

WORKDIR /app
COPY backend/pyproject.toml backend/README.md ./
RUN mkdir -p src/meshlink && echo '__version__ = "0.1.0"' > src/meshlink/__init__.py
RUN python -m pip install --extra-index-url https://www.piwheels.org/simple -e . \
    && rm -rf /root/.cache/pip
COPY backend/src ./src
COPY --from=frontend-builder /frontend/dist ./frontend/dist
COPY backend/entrypoint.sh /app/entrypoint.sh
RUN chmod +x /app/entrypoint.sh

EXPOSE 8096/tcp

LABEL version="0.1.0"
LABEL permissions='\
{\
  "ExposedPorts": {\
    "8096/tcp": {}\
  },\
  "HostConfig": {\
    "Privileged": true,\
    "Binds": [\
      "/dev:/dev:rw",\
      "/run/dbus:/run/dbus",\
      "/var/run/dbus:/var/run/dbus",\
      "/usr/blueos/extensions/meshtastic:/data"\
    ],\
    "ExtraHosts": [\
      "host.docker.internal:host-gateway"\
    ],\
    "PortBindings": {\
      "8096/tcp": [\
        {\
          "HostPort": "8096"\
        }\
      ]\
    }\
  }\
}'
LABEL authors='[{"name": "Brian", "email": "brian@bluerobotics.com"}]'
LABEL company='{"about": "Vehicle Meshtastic radio", "name": "Blue Robotics", "email": "support@bluerobotics.com"}'
LABEL type="device-integration"
LABEL readme='https://raw.githubusercontent.com/brianhBR/blueos-meshtastic/{tag}/README.md'
LABEL links='{"website": "https://bluerobotics.com", "source": "https://github.com/brianhBR/blueos-meshtastic"}'
LABEL requirements="core >= 1.1"

ENV MESH_BLUEOS_ADDRESS=http://host.docker.internal
ENV MESH_DATA_DIR=/data
ENV MESH_PORT=8096

ENTRYPOINT ["/app/entrypoint.sh"]
