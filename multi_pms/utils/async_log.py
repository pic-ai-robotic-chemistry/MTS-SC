#!/usr/bin/python
# -*- coding:utf-8 -*-

import logging
import time
import os
import re
import colorama
from colorama import Fore, Style
from logging.handlers import TimedRotatingFileHandler

colorama.init()


class AsyncLog(object):
    def __init__(self, logger=None, file_name=None):
        self.logger = logging.getLogger(logger)
        self.logger.setLevel(logging.DEBUG)
        self.log_time = time.strftime("%Y_%m_%d")
        if not os.path.exists("./logger_file/"):
            os.makedirs("./logger_file/")

        if not file_name:
            log_file_name = "./logger_file/scheduling.log"
        else:
            log_file_name = "./logger_file/" + file_name

        self.log_path = log_file_name

        fh = TimedRotatingFileHandler(filename=self.log_path, when="MIDNIGHT", interval=1, backupCount=3)
        fh.suffix = "%Y-%m-%d.log"
        fh.extMatch = re.compile(r"^\d{4}-\d{2}-\d{2}.log$")
        fh.setLevel(logging.DEBUG)

        ch = logging.StreamHandler()
        ch.setLevel(logging.INFO)

        formatter = logging.Formatter(
            "[%(asctime)s %(levelname)s] %(message)s", datefmt="%Y-%m-%d %H:%M:%S"
        )
        fh.setFormatter(formatter)
        ch.setFormatter(formatter)

        self.logger.addHandler(fh)
        self.logger.addHandler(ch)

        fh.close()
        ch.close()

    def info(self, message):
        self.logger.info(message)

    def info_green(self, message):
        self.logger.info(Fore.GREEN + message + Style.RESET_ALL)

    def info_yellow(self, message):
        self.logger.info(Fore.YELLOW + message + Style.RESET_ALL)
    
    def info_cyan(self, message):
        self.logger.info(Fore.CYAN + message + Style.RESET_ALL)

    def info_green_bright(self, message):
        self.logger.info(Fore.GREEN + Style.BRIGHT + message + Style.RESET_ALL)

    def info_yellow_bright(self, message):
        self.logger.info(Fore.YELLOW + Style.BRIGHT + message + Style.RESET_ALL)

    def info_red_bright(self, message):
        self.logger.info(Fore.RED + Style.BRIGHT + message + Style.RESET_ALL)

    def warning(self, message):
        self.logger.warning(message)
    
    def debug(self, message):
        self.logger.debug(message)
