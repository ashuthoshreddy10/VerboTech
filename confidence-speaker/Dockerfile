# syntax=docker/dockerfile:1

# ---------- build ----------
FROM node:22-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .

# Vite inlines env vars at build time, so the backend URL and Firebase config
# must be supplied as build arguments - setting them at runtime has no effect.
#
# Docker's linter flags VITE_FIREBASE_API_KEY as "secrets in ARG/ENV". That
# warning does not apply here: a Firebase *web* API key is a public client
# identifier, not a credential - it ships inside the JS bundle by design and
# is secured by Firebase Auth rules and authorised-domain settings, not by
# being hidden. Moving it to a secret mount would achieve nothing, since Vite
# bakes the value into the output either way. Genuine secrets (the NVIDIA key,
# the VAPID private key) live only in the backend environment.
ARG VITE_BACKEND_URL
ARG VITE_FIREBASE_API_KEY
ARG VITE_FIREBASE_AUTH_DOMAIN
ARG VITE_FIREBASE_PROJECT_ID
ARG VITE_FIREBASE_APP_ID
ARG VITE_SUPPORT_EMAIL
ENV VITE_BACKEND_URL=$VITE_BACKEND_URL \
    VITE_FIREBASE_API_KEY=$VITE_FIREBASE_API_KEY \
    VITE_FIREBASE_AUTH_DOMAIN=$VITE_FIREBASE_AUTH_DOMAIN \
    VITE_FIREBASE_PROJECT_ID=$VITE_FIREBASE_PROJECT_ID \
    VITE_FIREBASE_APP_ID=$VITE_FIREBASE_APP_ID \
    VITE_SUPPORT_EMAIL=$VITE_SUPPORT_EMAIL

RUN npm run build

# ---------- serve ----------
FROM nginx:1.27-alpine AS runtime

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

HEALTHCHECK --interval=30s --timeout=5s --retries=3 \
  CMD wget -q --spider http://127.0.0.1/ || exit 1

CMD ["nginx", "-g", "daemon off;"]
