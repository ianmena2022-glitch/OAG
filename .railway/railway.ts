import { defineRailway, github, project, service, volume } from "railway/iac";
// This repository manages only its own resources in the environment. Other
// repositories export their own partial name.
// See https://docs.railway.com/infrastructure-as-code#multi-repo-projects
export const partial = "OGSA";
export default defineRailway(() => {
  const OGSA = service("OGSA", {
    source: github("ianmena2022-glitch/OAG", { branch: "main", checkSuites: false }),
    build: { buildEnvironment: "V3", builder: "DOCKERFILE", dockerfilePath: "backend/Dockerfile" },
    healthcheck: "/health",
    healthcheckTimeout: 30,
    // Igual que el viejo railway.toml. ON_FAILURE es el default de Railway
    // (se guarda vacío), por eso solo se fija la cantidad de reintentos.
    deploy: { restartPolicyMaxRetries: 3 },
    // Volumen con los archivos subidos (UPLOAD_DIR=/data/ogsa_uploads).
    // Si no se declara, IaC lo desconecta del servicio.
    volumeMounts: { "/data": volume("ogsa-volume", { sizeMB: 50000, region: "us-west2" }) },
    replicas: { "us-west2": 1 },
    networking: { privateNetworkEndpoint: "sunny-celebration" },
  });

  return project("OGSA", {
    variables: { managed: false },
    resources: [OGSA],
  });
});
