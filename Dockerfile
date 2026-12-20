# Only portable managed assemblies are published. No target-CPU commands in final stage.
FROM --platform=$BUILDPLATFORM mcr.microsoft.com/dotnet/sdk:10.0.405@sha256:75e4e163eab3277548a21815b44d3ac4aef3ecfd86150ab7543ba9074555dc2e AS build
RUN --mount=type=bind,target=/src,rw cd /src && sh dev/publish.sh /out

FROM mcr.microsoft.com/dotnet/runtime:10.0.16@sha256:3060a8127b75c80630db14cd7387cab7edab7dd8f51468baf37e03f7aceda7f8
COPY --from=build --chown=app:app /out/ /home/app/
WORKDIR /home/app
USER app
HEALTHCHECK --interval=15s --timeout=6s --start-period=15s --retries=3 CMD ["dotnet","test-client/DurangoTestClient.dll","--health-check"]
ENTRYPOINT ["sh","entrypoint.sh"]
