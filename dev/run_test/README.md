# run-tests
### An utility script to run QualCoder's tests one by one to detetct bugs, errors and segfaults of the test utility. 
---
This script Reads each file that is `test_*.py` in `tests/` one by one. It does that to avoid segfaults of unittest (that can occur when trying to run all the tests at once). It also generates a log in `tests/log` 

> Since it only uses stdlib and lives inside tests/, it is more conveient to be a "folder module"

#### Usage:

run-tests [-a|--arguments]

arguments:
  -h, --help            show this help message and exit
  -c, --clear           clear logs from tests/log
  -l LOG_LEVEL, --log-level LOG_LEVEL
                        define log level. Deafult: info

##### Running with deafult Python:

It is required to go (`cd`) to `tests`

```bash
#Activate the virtual enviroment
source .venv/bin/activate # Unix like (Mac, Linux, BSD, etc)
.venv\Scripts\activate.bat # Windows (cmd.exe)
.venv\Scripts\activate.ps1 # Windows (PowerShell) 
cd tests # Goes to tests/
python -m run_test
```

##### Running with uv:

One can run the utility with uv by calling 

1. By going into utility's root (`cd dev/uv_req_sync/`) before before running it
```bash
cd dev/uv_req_sync # Goes to utility root
uv run uv-req-sync # Just run the utility, uv will download the 
                   # dependencies and build them on the first run
uv run force-req-sync # This command is the same as -f|--force
                      # for regular python
```

2. By passing the `--project` flag to uv (command):

```bash
# cd path/to/QualCoder/
uv run --project dev/uv_req_sync uv-req-sync
```

> [!TIP]
> uv also can pass command arguments to the utility just like regular with Python
>
> e.g.`uv run uv-req-sync -m`