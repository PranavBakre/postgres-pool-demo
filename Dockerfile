FROM node:22-alpine
WORKDIR /demo
RUN npm install --no-audit --no-fund pg@8.16.3
CMD ["node", "src/app.mjs"]
