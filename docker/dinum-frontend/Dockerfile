# ---- Front-end image ----
FROM --platform=$BUILDPLATFORM node:22.23.4-alpine AS frontend-deps

RUN apk upgrade --no-cache ca-certificates

WORKDIR /home/frontend/

COPY ./src/frontend/package.json ./package.json
COPY ./src/frontend/package-lock.json ./package-lock.json

RUN npm ci

COPY .dockerignore ./.dockerignore
COPY ./src/frontend/ .

# ---- Front-end builder image ----
FROM frontend-deps AS meet-builder

WORKDIR /home/frontend

ENV VITE_APP_TITLE="Visio"
ENV VITE_BUILD_SOURCEMAP="true"

RUN npm run build

# Inject PostHog sourcemap metadata into the built assets
# This metadata is essential for correctly mapping errors to source maps in production
RUN set -e && \
    npx @posthog/cli@0.4.8 sourcemap inject --directory ./dist/assets

COPY ./docker/dinum-frontend/dinum-styles.css \
    ./dist/assets/

COPY ./docker/dinum-frontend/logo.svg \
    ./dist/assets/logo.svg

COPY ./docker/dinum-frontend/assets/ \
    ./dist/assets/

COPY ./docker/dinum-frontend/fonts/ \
    ./dist/assets/fonts/

# Load the DINUM stylesheet and the Marianne Regular font from the HTML head,
# along with the bundle. home.html is the copy of index.html served on "/".
RUN sed -i 's|</head>|<link rel="preload" as="font" type="font/woff2" crossorigin href="/assets/fonts/Marianne-Regular-subset.woff2"><link rel="stylesheet" href="/assets/dinum-styles.css"></head>|' \
    ./dist/index.html ./dist/home.html

# ---- Addons builder image ----
FROM --platform=$BUILDPLATFORM node:22.23.4-alpine AS addons-builder

RUN apk upgrade --no-cache ca-certificates

WORKDIR /home/addons/outlook

COPY ./src/addons/outlook/package.json ./package.json
COPY ./src/addons/outlook/package-lock.json ./package-lock.json

RUN npm ci

COPY ./src/addons/outlook/ .

RUN npx webpack --mode production


# ---- Thunderbird add-on builder image ----
FROM --platform=$BUILDPLATFORM node:22.23.4-alpine AS thunderbird-addon-builder

RUN apk upgrade --no-cache ca-certificates

WORKDIR /home/addons/thunderbird

COPY ./src/addons/thunderbird/package.json ./package.json
COPY ./src/addons/thunderbird/package-lock.json ./package-lock.json

RUN npm ci --ignore-scripts

COPY ./src/addons/thunderbird/ .

# Only the pages of the sign-in popup are served from this image. The add-on
# itself is built for one deployment and installed from an .xpi, see
# src/addons/thunderbird/README.md.
RUN npm run build:web


# ---- Front-end image ----
FROM nginx/nginx-unprivileged:1.31.11-alpine3.24 AS frontend-production

USER root
RUN apk add --no-cache --upgrade 'libxml2>=2.13.9-r3' \
    'busybox>=1.37.0-r32' \
    'busybox-binsh>=1.37.0-r32' \
    'ssl_client>=1.37.0-r32' && \
    apk del curl && \
    rm -f /usr/share/nginx/html/50x.html
USER nginx

# Un-privileged user running the application
ARG DOCKER_USER
USER ${DOCKER_USER}

COPY --from=meet-builder \
    /home/frontend/dist \
    /usr/share/nginx/html

COPY --from=addons-builder \
    /home/addons/outlook/dist \
    /usr/share/nginx/html/addons/outlook

COPY --from=thunderbird-addon-builder \
    /home/addons/thunderbird/dist/web \
    /usr/share/nginx/html/addons/thunderbird

COPY ./docker/dinum-frontend/nginx/default.conf /etc/nginx/conf.d
COPY ./docker/files/usr/local/bin/entrypoint /usr/local/bin/entrypoint

ENTRYPOINT [ "/usr/local/bin/entrypoint" ]

CMD ["nginx", "-g", "daemon off;"]
