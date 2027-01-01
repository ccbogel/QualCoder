# build_appimage
### The system-agnostic build orchestrator for producing AppImages from local or containerized environments.
---
This script orchestrates the build of an AppImage for the application, abstracting away the differences between building **locally** on the host system and building inside a **container**. It accepts a version string to be embedded/renamed by the underlying buildscript, and toggles the containerized build path when requested.

By handling both modes behind a single entrypoint, the utility keeps the release process reproducible across operating systems — developers can iterate locally, while CI (or users on unsupported distros) can build inside the container with the same command.

>[!CAUTION]
> The utility is deliberately isolated from the application's source code and
> development/runtime environment. It should be invoked from its own directory,
> and (if building locally) with its own dependency list installed. Mixing its
> environment with the application's environment is not supported.

>[!TIP]
> The steps here assume you have Python (and, for containerized builds, a working
> container runtime such as `podman` or `docker`) already installed and on your `PATH`.
> If you don't have a container runtime, you can still build locally by omitting the
> `-c`/`--container` flag. If using `podman` it is recomended to pass a env variable
> ```bash
> export DOCKER_HOST=unix://$XDG_RUNTIME_DIR/podman/podman.sock
> ```

#### Usage:

```bash
build-appimage [-h] [-v VERSION] [-c]
```

Arguments:

```
  -h, --help         show this help message and exit
  -c, --container    weather the AppImage Would be built on a container or not
  --clear-logs       pass this flag to clear the AppImage logs
  -m, --metadata     only runs the AppImage metadata update
```

##### Running locally:

>[!CAUTION]
> Running the script directly thorught `bash dev/qualcoder-appimage/build_appimage.sh` is possible
> but you'd need to pass the following args to the script: <container>(bool)"
> e.g.
> ```bash
> bash build_appimage.sh true
> ``` 
> Be carefull you'd run that at yout own risk

When no `-c`/`--container` flag is passed, the utility runs the build directly on the host (if it is a linux). Ensure the build dependencies for the target AppImage are available on your system.

```bash
cd dev/qualcoder-appimage           # Goes to the utility root
python -m venv .venv                # create a virtual environment

# Activate the virtual environment
source .venv/bin/activate           # Unix like (Mac, Linux, BSD, etc)
.venv\Scripts\activate.bat          # Windows (cmd.exe)
.venv\Scripts\activate.ps1          # Windows (PowerShell)

pip install docker version
cd src                              # goes into the src dir
python -m build_appimage -c
python -m build_appimage.metadata   # only generates the metadata for the AppImage
```

##### Running with uv:

If you use `uv`, you can run the utility without manually creating or activating a virtual environment. From the utility root:

```bash
cd dev/qualcoder-appimage    # Goes to the utility root
uv run build-appimage        # local build
uv run build-appimage -c     # containerized build
uv run generate-metadata     # only generates the metadata AppImage
```

Alternatively, pass the `--project` flag from the application root:

```bash
uv run --project dev/qualcoder-appimage build-appimage
uv run --project dev/qualcoder-appimage metadata-generate # same as -m
```

##### Running with a container:

Passing `-c`/`--container` delegates the build to a container image, which is the recommended path for reproducible, system-agnostic builds. The host only needs a functioning container runtime.

```bash
cd dev/qualcoder-appimage/
python -m build_appimage -c
```
