import logging
from datetime import UTC, datetime
from pathlib import Path

TESTS_DIR=Path(__file__).parent.parent.parent.parent

def logger_init()->logging.Logger:
    timestamp_file= datetime.now(UTC).strftime("%Y-%d-%m.%H-%M-%S")
    logger=logging.getLogger(__name__)
    logging.basicConfig(
        filename=f'qc-test-run.{timestamp_file}.log', 
        level=logging.INFO
    )

    return logger
def main() -> None:
    print(TESTS_DIR)

if __name__ == "__main__":
    main()