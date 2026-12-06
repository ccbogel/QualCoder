import logging
import sys
from argparse import ArgumentParser, Namespace
from datetime import UTC, datetime
from pathlib import Path

TESTS_DIR=Path(__file__).parent.parent.parent.parent
LOG_DIR=TESTS_DIR/"log"


def argparser()->Namespace:
    """
    # argparser
    ---
    
    ## Description:

    Parses arguments

    ---

    ## Output:

    args:argparse.Namespace -> The arguments namespace

    ---
    ## Implemented:
    
    -h | --help (built-in)
    -c | --clear -> Clear all logs and exit
    
    ---

    ## Declaration

    ```python
    def argparser() -> argparse.Namespace:
    ```
    """
    parser = ArgumentParser(
                    prog='run_test',
                    description='An utility script to run QualCoder\'s tests one by one\n\
                                 to detetct bugs, erros and segfaults of the test utility',
    )
    parser.add_argument(
        '-c',
        '--clear', 
        help='clear logs from tests/log', 
        action='store_true',
        default=False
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

    `_`
    `None`

    ---

    ## Declaration

    ```python
    def clear_logs() -> None
    ```
    """
    
    for file in LOG_DIR.iterdir():
        if file.suffix != ".log":
            continue    
        print(f"Deleting {file.name}...")
        file.unlink()
        print("File deleted!")
    print("Deleting test/log")
    LOG_DIR.unlink()
    print("Driectory deleted")

def logger_init()->tuple[logging.Logger,Path]:
    """
    # logger_init()
    ---

    ## Description:
    
    Initialize the logger and return its path and object
    
    ---
    Args:
    
    _:None

    ---

    ## Outputs:

    `logger:logging.Logger` -> The logger object 

    `log_file: pathlib.Path` -> The logfile path

    ---

    ## Declaration

    ```python
    def logger_init() -> tuple[logging.Logger,pathlib.Path]
    ```
    """


    LOG_DIR.mkdir(parents=True, exist_ok=True)
    timestamp_file= datetime.now(UTC).strftime("%Y-%d-%m.%H-%M-%S")
    logger=logging.getLogger(__name__)
    log_file=LOG_DIR/f"qc-test-run.{timestamp_file}.log"
    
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
    
    return logger, log_file

def process() -> None:
    logger,log_path=logger_init()
    logger.info(f"Logger initialized, file is saved at {log_path}")
    print(TESTS_DIR)

def main() -> None:
    args=argparser()

    if args.claer is True:
        clear_logs()
        sys.exit()
    
    process()

if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCtrl+C was pressed!Exiting gracefully")
    
    sys.exit()