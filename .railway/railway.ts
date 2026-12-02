import { defineRailway, github, project, service } from "railway/iac";

export const partial = "learning-assistant";

export default defineRailway(() => {
  const learningAssistant = service("learning-assistant", {
    source: github("ngwddd/learning-assistant", { branch: "main", checkSuites: true }),
    build: { buildEnvironment: "V3", builder: "DOCKERFILE" },
    healthcheck: "/readyz",
    healthcheckTimeout: 60,
    replicas: { iad: 1 },
    deploy: { sleepApplication: true },
  });

  return project("remarkable-mindfulness", {
    variables: { managed: false },
    resources: [learningAssistant],
  });
});
