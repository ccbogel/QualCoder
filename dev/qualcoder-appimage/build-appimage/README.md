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
  -h, --help                      show this help message and exit
  -v VERSION, --version VERSION   the version to be passed to be renamed later by the buildscript
  -c, --container                 whether the AppImage would be built on a container or not
```

##### Running locally:

>[!CAUTION]
> Running the script directly thorught `bash dev/qualcoder-appimage/build-appimage/build_appimage.sh` is possible
> but you'd need to pass the following args to the script: <version> (ex: 4.0) <container>(bool) "<zsync URI>" (zsync|<URL||file://path>)"
> e.g.
> ```bash
> bash build_appimage.sh 1.0 true "zsync|file:///home/betor/Projetos/QC/code/QualCoder/QualCoder-1.0-x86_64.AppImage.zsync"
> ``` 
> This is however not recomended and you'd run that at yout own risk

When no `-c`/`--container` flag is passed, the utility runs the build directly on the host (if it is a linux). Ensure the build dependencies for the target AppImage are available on your system.

```bash
cd dev
cd qualcoder-appimage/build_appimage/     # Goes to the utility root
python -m venv .venv                      # create a virtual environment

# Activate the virtual environment
source .venv/bin/activate                 # Unix like (Mac, Linux, BSD, etc)
.venv\Scripts\activate.bat                # Windows (cmd.exe)
.venv\Scripts\activate.ps1                # Windows (PowerShell)

pip install docker
cd src                                    # goes into the src dir
python -m build_appimage -v 1.2.3
```

##### Running with uv:

If you use `uv`, you can run the utility without manually creating or activating a virtual environment. From the utility root:

```bash
cd dev/qualcoder-appimage/build_appimage
uv run build-appimage -v 1.2.3        # local build
uv run build-appimage -v 1.2.3 -c     # containerized build
```

Alternatively, pass the `--project` flag from the application root:

```bash
uv run --project dev/qualcoder-appimage/build_appimage build-appimage -v 1.2.3
uv run --project dev/qualcoder-appimage/build_appimage build-appimage -v 1.2.3 -c
```

##### Running with a container:

Passing `-c`/`--container` delegates the build to a container image, which is the recommended path for reproducible, system-agnostic builds. The host only needs a functioning container runtime.

```bash
cd dev/qualcoder-appimage/
python -m build_appimage -v 1.2.3 -c
```

> [!TIP]
> The `--version` value is passed through to the buildscript, which is responsible
> for renaming/embedding it in the final artifact.
>
> e.g. `build-appimage -v 1.2.3` builds and names the output for version `1.2.3`,
> while `build-appimage -v 1.2.3 -c` does the same inside a container.