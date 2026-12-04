# QualCoder Arch Installation Guide - as of December 4th 2026

>[<- Back to readme](../../README.md)

---

## Official Status: 
As of this data QualCoder has a "system package" generator script (PKGBUILD)+[build-arch.sh] that downloads our deps from [PyPi](https://pypi.org) and builds the Arch package (`.pkg.tar.zst`) following the `--one-dir` spec for PyInstaller.

>[!CAUTION]
>This is not compliant with the [Arch Packaging Guidelines](https://wiki.archlinux.org/title/Arch_package_guidelines) and we are aware about that.
>We have a contributor working in building a fully compatible PKGBUILD and uploading it here and to the [Arch User Repository (AUR)](https://aur.archlinux.org/) - whenever the AUR allows for new packages and/or orphan request ([see here](https://aur.archlinux.org/register) - acessed on 04/12/2026). However System-Packaging Python Applications in major distros (Arch, Debian and Fedora) is hard and often require manually packaging dependencies and solving dependency hells since they mandate to avoid using PyPi.

### Following our instalation

To install the "Official package" we provide, run the following command:

```bash
curl -LsSf https://raw.githubusercontent.com/ccbogel/QualCoder/master/dev/qualcoder-arch/build-arch.sh| bash
```

> Of course `curl` (or `wget`) is required

>[!Tip]
>This method will download the tarball source code from GitHub; build the virtual enviroment 
>"compile the code" via pyinstaller; and only then use `pacman`'s `makepkg` command.

## Is this the only method?

**Not at all!**

You can still run it from source ([`run_from_source_Linux.sh`](file://../run_from_source_Linux.sh)) or download the `--one-file` binary!

Also there's an [unnoficial AUR PKGBUILD](https://aur.archlinux.org/packages/qualcoder-bin)(`qualcoder-bin`) maintained by [AlphaJack](https://aur.archlinux.org/account/AlphaJack). This PKGBUILD ships the `--one-file` spec for PyInstaller as a system package.

>[!CAUTION]
> We do not know the maintainer of this PKGBUILD, however the files are downloaded and sourced straight from this repository. As far as we are aware no malicious file exist there but, as with anything in the AUR we recommend caution and knowledge of what you are getting into. You are at your own risk there

>[!CAUTION]
> DO NOT USE/INSTALL the `qualcoder` PKGBUILD from the AUR. This version is really old (release 3.0) and thus unmaintained. We plan on get access to its maintainment as soon as the AUR let us do so.


