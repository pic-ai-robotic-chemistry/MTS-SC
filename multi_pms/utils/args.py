import argparse


def parse_arguments():
    parser = argparse.ArgumentParser(description="Run MTS-SC.")

    # ---------------------scheduling params------------------
    parser.add_argument("--debug", action="store_true", default=False, help="enable debug mode")
    parser.add_argument("--recover", action="store_true", default=False, help="enable recover mode")

    return parser.parse_args()
