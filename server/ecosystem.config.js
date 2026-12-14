module.exports = {
  apps: [{
    name: "sc-manifest",
    cwd: "/home/mellon/sc-manifest/server",
    script: "venv/bin/python",
    args: "-m uvicorn app:app --host 0.0.0.0 --port 8787",
    interpreter: "none",
    max_memory_restart: "800M",
    env: {
      SC_PUBLIC_URL: "https://sc.mel-lon.eu",
      SC_DATA_DIR: "/home/mellon/sc-manifest/data"
    }
  }]
};
