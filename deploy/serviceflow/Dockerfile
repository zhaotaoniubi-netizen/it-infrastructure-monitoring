FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /src
COPY upstream/backend/pom.xml ./
COPY upstream/backend/src ./src
RUN mvn --batch-mode --no-transfer-progress package
FROM eclipse-temurin:21-jre
WORKDIR /app
RUN mkdir -p /app/data && chown -R 10001:0 /app/data
COPY --from=build /src/target/helpdesk-0.0.1-SNAPSHOT.jar app.jar
USER 10001
EXPOSE 8080
ENTRYPOINT ["java","-jar","app.jar"]
