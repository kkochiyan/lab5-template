const newman = require("newman");

const { KEYCLOAK_TEST_PASSWORD, KEYCLOAK_CLIENT_SECRET } = process.env;
if (!KEYCLOAK_TEST_PASSWORD || !KEYCLOAK_CLIENT_SECRET) {
  console.error("Задайте KEYCLOAK_TEST_PASSWORD и KEYCLOAK_CLIENT_SECRET в .env");
  process.exit(1);
}

newman.run({
  collection: require("./collection.json"),
  environment: require("./environment.json"),
  envVar: [
    { key: "password", value: KEYCLOAK_TEST_PASSWORD },
    { key: "clientSecret", value: KEYCLOAK_CLIENT_SECRET },
  ],
  reporters: ["cli"],
  delayRequest: 100,
  timeoutRequest: 10_000,
  timeout: 120_000,
  ignoreRedirects: true,
}, (error, summary) => {
  if (error) {
    console.error("Ошибка запуска Newman", error.message);
    process.exitCode = 1;
    return;
  }

  const { failures, executions } = summary.run;
  if (failures.length) process.exitCode = 1;

  // В исходной коллекции v2 на каждый из 16 запросов приходится один тест.
  const incomplete = executions.some(({ assertions }) =>
    !assertions?.length || assertions.some(test => test.skipped)
  );
  if (executions.length < 16 || incomplete) {
    console.error("Коллекция v2 выполнена не полностью");
    process.exitCode = 1;
  }
});
