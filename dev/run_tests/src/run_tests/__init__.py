import importlib.util
import logging
import subprocess
import sys
import time
import unittest
from argparse import ArgumentParser, Namespace
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from types import ModuleType

PROJECT_ROOT=Path(__file__).parent.parent.parent.parent.parent
TESTS_DIR=PROJECT_ROOT/"tests"
LOG_DIR=TESTS_DIR/"log"

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

def argparser()->Namespace:
    """
    # argparser
    ---
    
    ## Description:

    Parses arguments

    ---

    Args:

    _:None

    ---

    ## Outputs:
    **args**
    `argparse.Namespace`
    - Arguments namespace
    
    ---
    ## Implemented:
    
    -h | --help (built-in)
    -l | --log-level -> Set up loglevel (deafult= info)
    -c | --clear -> Clear all logs and exit

    """
    parser = ArgumentParser(
                    prog='run_test',
                    description='An utility script to run QualCoder\'s tests one by one\n\
                                 to detetct bugs, erros and segfaults of the test utility\n\
                                 or the test itself',
    )
    parser.add_argument(
        '-c',
        '--clear', 
        help='clear logs from tests/log', 
        action='store_true',
        default=False
    )

    parser.add_argument(
        '-l',
        '--log-level', 
        help='define log level. Deafult: info', 
        type=str,
        default="info"
    )
    args = parser.parse_args()
    return args

def clear_logs() -> None:
    """
    # clear_logs()
    ---

    ## Description:
    
    Delete all logs from tests/log
    
    ---
    Args:
    
    _:None

    ---

    ## Outputs:
    **_**
    `None`

    ---
    """
    count=0
    for file in LOG_DIR.iterdir():
        if file.suffix not in [".log",".txt"]:
            continue    
        print(f"Deleting {file.name}...")
        file.unlink()
        print("File deleted!")
        count += 1
    if count == 0:
        print("No log files to delete")
    print(f"{count} logs deleted")

def logger_init(args:Namespace)->tuple[logging.Logger,Path,str]:
    """
    # logger_init()
    ---

    ## Description:
    
    Initialize the logger and return its path and object
    
    ---
    Args:
    
    args:Namespace
    - CLI Arguments
    ---

    ## Outputs:
    **logger**
    `logging.Logger`
    - The logger object 

    **log_file**
    `pathlib.Path`
    - The logfile path
    """


    LOG_DIR.mkdir(parents=True, exist_ok=True)
    timestamp_file= datetime.now(UTC).strftime("%Y-%d-%m.%H-%M-%S")
    logger=logging.getLogger(__name__)
    log_file=LOG_DIR/f"qc-test-run.{timestamp_file}.log"
    log_level=args.log_level()
    if log_level is not None:
        match str(log_level).lower():
            case "debug":
                logger.setLevel(logging.DEBUG)
            case "info":
                logger.setLevel(logging.INFO)
            case "warning" | "warn":
                logger.setLevel(logging.WARNING)
            case "error"| "err":
                logger.setLevel(logging.ERROR)
            case _:
                print(f"Invalid option \"{log_level}\". Exiting")
                sys.exit(1)
    logger.setLevel(logging.INFO)
    # Formater
    fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(message)s")
    
    # File Handler
    fh = logging.FileHandler(log_file)
    fh.setFormatter(fmt)
    logger.addHandler(fh)

    # Console handler
    ch = logging.StreamHandler(sys.stdout)
    ch.setFormatter(fmt)
    logger.addHandler(ch)
    
    return logger, log_file, timestamp_file

def locate_test_files(logger:logging.Logger)-> list[Path]:
    """
    # locate_test_files()
    ---

    ## Description:

    Locates the test_*.py files in test and adds them to a list

    ---

    Args:

    logger:logging.Logger
    - Just for the logging

    ---

    ## Outs:

    **test_files**
    `list[str]`
    - A list containing each test_*.py file
    
    """
    logger.debug(f"Locating Tests in {TESTS_DIR.name}")
    test_files=[]
    for file in TESTS_DIR.iterdir():
        if file.suffix != ".py" or "test" not in file.stem.split("_"):
            continue 
        test_files.append(file)
        logger.info(f"{file.stem} is a test")
    if len(test_files) >= 1:
        return test_files
    logger.error("No tests detected! Exitting")
    sys.exit(1)

def find_tests_in_file(
    testfile:Path,
    module:ModuleType,
    loader:unittest.TestLoader,
    logger:logging.Logger
) -> unittest.TestSuite|None:
    """
    # find_tests_in_file()
    ---

    ## Description:

    Loads each test as a module

    ---

    Args:
    
    testfile:Path,
     - Just for logging
    module:ModuleType,
     - The module to be imported
    loader:unittest.TestLoader,
     - The test Loader
    logger:logging.Logger
     - Just for logging

    ---

    ## Outs:

    **suite**
    `unittest.TestSuite|None`
    - The test suite

    """
    try:
        suite=loader.loadTestsFromModule(module)
        logger.debug(f"{suite.countTestCases()} tests loaded from {testfile.name}")
        return suite
    except BaseExceptionGroup as e:
        logger.error(f"ERROR:{e}")
        return None

def iter_tests(suite:unittest.TestSuite, logger:logging.Logger)->Iterator[unittest.TestCase]:
    """
    # iter_tests
    ---
    
    ## Descr
    A recursive generator that pauses itself when it reaches another depth itter
    
    ---
    
    Args:

    suite:unittest.TestSuite 
    - The test suite
    logger:logging.Logger
    - Just for Logging
    
    ---

    ## Outs

    `Iterator[unittest.TestCase]`
    
    """
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            logger.debug(f"Found a test suite: {item}")
            yield from iter_tests(item, logger)
        else:
            yield item

def run_test(test:unittest.TestCase, logger:logging.Logger)->str|None:
    """
    # run_test
    ---

    ## Descr

    Run the test

    ---
    Args:

    test:unittest.TestCase
    - The test itself
    logger:logging.Logger
    - Just for logging

    ---

    ## Outputs
    **test_id**
    `str`
    - If fails
    
    **_**
    `None`
    - If succeeds
    """
    test_id = test.id()
    logger.debug(f"Running test {test_id}")
    cmd=[sys.executable, "-m", "unittest", test_id, "-v"]
    proc = subprocess.run(cmd,check=False, capture_output=True,text=True,)
    if proc.returncode == 0:
        logger.info(f"{test_id}:PASSED")
        return
    elif proc.returncode < 0:
        logger.error(f"{test_id} CRASHED with signal {-proc.returncode}")
        logger.error(proc.stdout)
        logger.error(proc.stderr)
    else:
        print(f"{test_id}:FAILED")
        logger.error(proc.stderr)
        logger.error(proc.stderr)
    return test_id

def process(args:Namespace) -> None:
    """
    The bulk of the logic
    """
    # Initializes Logger
    logger,log_path, timestamp_file=logger_init(args)
    logger.debug(f"Logger initialized, file is saved at {log_path}")
    
    # Finde test_*.py
    test_files=locate_test_files(logger)
    logger.info(f"{len(test_files)} test files located")
    
    # Start loading tests one by one
    loader=unittest.TestLoader()
    failed_tests=[]
    
    for test_file in test_files:
        module_name = f"tests.{test_file.stem}"
        logger.debug(f"Importing {module_name}")
        try:
            module = importlib.import_module(module_name)
        except ModuleNotFoundError:
            logger.critical(f"Could not import {module_name} — skipping")
            continue
        # Load Module       
        suite=find_tests_in_file(test_file,module,loader,logger)
        if suite is None:
            logger.error(f"During loading test suite {test_file.name} an error occured. Skipping it...")
            continue
        for test in iter_tests(suite, logger):
            _return=run_test(test,logger)
            if _return is not None:
                failed_tests.append(_return)
    
    fails=len(failed_tests)
    if fails >= 1:
        logger.error(f"Failed Tests: {fails}")
        for t in failed_tests:
            logger.error(f"{t} failed")
        with open(LOG_DIR/f"qc-test-fails.{timestamp_file}.txt","x") as x:
            x.writelines(failed_tests)
    
    logger.debug("Done")

def main() -> None:
    """
    The main entry point
    """
    args=argparser()
    if args.clear is True:
        clear_logs()
        sys.exit()
    start = time.perf_counter()
    process(args)
    elapsed = time.perf_counter() - start
    print(f"done in {elapsed:.3f}s")
    sys.exit()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCtrl+C was pressed!Exiting gracefully")
        sys.exit()