import { defineRailway, github, project, service, volume } from "railway/iac";

export const partial = "learning-assistant";

export default defineRailway(() => {
  const data = volume("learning-assistant-volume", { region: "iad", sizeMB: 500 });
  const learningAssistant = service("learning-assistant", {
    source: github("ngwddd/learning-assistant", { branch: "main", checkSuites: true }),
    build: { buildEnvironment: "V3", builder: "DOCKERFILE" },
    healthcheck: "/readyz",
    healthcheckTimeout: 60,
    replicas: { iad: 1 },
    volumeMounts: { "/data": data },
    deploy: { sleepApplication: true },
  });

  return project("remarkable-mindfulness", {
    variables: { managed: false },
    resources: [learningAssistant, data],
  });
});
