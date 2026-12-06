# run-tests
### An utility script to run QualCoder's tests one by one to detetct bugs, errors and segfaults of the test utility. 
---
This script Reads each file that is `test_*.py` in `tests/` one by one. It does that to avoid segfaults of unittest (that can occur when trying to run all the tests at once). It also generates a log in `tests/log` for later debugging.

>[!CAUTION]
>The utility is designed to be isolated from QualCoder's source code and develop/runtime 
>enviroment.It is recomended to call it directally from it's own enviromen by going (`cd`) 
>to `dev/run-tests` or `dev/run-tests/src` dependending on the tool used to summon the utility

>[!TIP]
>The steps here assume you have uv already installed and added it to your PATH. 
>If you don't have it (or don't want to install it) on your system, you can first
>install it via `pip` + `venv` on your virtual enviroment (Qualcoder's or utility's)
>
>```bash
>cd dev/uv_req_sync/ # Goes to utility root
># or cd path/to/QualCoder/
>#QualCoder's root if you want to use it
># in development/use (your choice)
>python -m venv .venv # create a virtual enviroment
>
>#Activate the virtual enviroment
>source .venv/bin/activate # Unix like (Mac, Linux, BSD, etc)
>.venv\Scripts\activate.bat # Windows (cmd.exe)
>.venv\Scripts\activate.ps1 # Windows (PowerShell) 
>
>pip install uv
>uv sync
>```

#### Usage:

run-tests [-a|--arguments]

arguments:
  -h, --help                           show this help message and exit
  -c, --clear                          clear logs from tests/log
  -l LOG_LEVEL, --log-level LOG_LEVEL  define log level. Deafult: info

##### Running with deafult Python:

It is remomended to go into the utiliy's directory (`cd dev/run_tests/`) before running it

```bash
cd dev/run_tests/    # Goes to utility root
python -m venv .venv # create a virtual enviroment

#Activate the virtual enviroment
source .venv/bin/activate  # Unix like (Mac, Linux, BSD, etc)
.venv\Scripts\activate.bat # Windows (cmd.exe)
.venv\Scripts\activate.ps1 # Windows (PowerShell) 

pip install polib # required by some tests

cd src # goes into the src dir
python -m run_tests
```

##### Running with uv:

One can run the utility with uv in three ways ways:

> [!TIP]
> uv also can pass command arguments to the utility just like regular with Python
>
> e.g.`uv run run_test -c`

1. By going into utility's root (`cd dev/uv_req_sync/`) before before running it
```bash
cd dev/run_tests       # Goes to utility root
uv run run_tests       # Just run the utility, uv will download the 
                       # dependencies and build them on the first run
uv run clear-test-logs # This command is the same as -f|--force
                       # for regular python
```

2. By passing the `--project` flag to uv (command):

```bash
# cd path/to/QualCoder/
uv run --project dev/run_test run_test
```

3. By calling the scripts directly from project root

>[!CAUTION]
>Callling the utility from project root may create a unified virtual enviroment, this should not influence 
>packaging or development Anyway, it is recomended to call it directally from it's own enviromen by going (`cd`) 
>to `dev/run-tests` or `dev/run-tests/src` dependending on the tool used to summon the utility

```bash
cd path/to/QualCoder   # Goes to project root
uv run run_tests       # Just run the utility, uv will download the 
                       # dependencies and build them on the first run
uv run clear-test-logs # This command is the same as -c|--clean
                       # for regular python
```