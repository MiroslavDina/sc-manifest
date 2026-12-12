// Edit paths + SC_PUBLIC_URL IN THIS FILE (keep the name), then: pm2 start ecosystem.config.js
// nginx in Docker -> use --host 0.0.0.0 below (the container cannot reach host 127.0.0.1)
module.exports = {
  apps: [{
    name: "sc-manifest",
    cwd: "/home/mellon/sc-manifest/server",
    script: "venv/bin/uvicorn",
    args: "app:app --host 0.0.0.0 --port 8787",
    interpreter: "none",
    max_memory_restart: "1G",
    env: {
      SC_PUBLIC_URL: "https://sc.mel-lon.eu",
      SC_DATA_DIR: "/home/mel-lon/sc-manifest/data"
    }
  }]
};
