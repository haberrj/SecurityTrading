#!/usr/bin/python3

# Author: Ron Haber
# Date 3.1.2020
# This script will grab individual stock price and determine which stocks are currently in an uptrend

import os, sys
import json, csv
import pandas as pd 
import numpy as np 
import yahoo_fin.stock_info as si


# Consider linear regression https://stackoverflow.com/questions/10048571/python-finding-a-trend-in-a-set-of-numbers
# Or consider least squares
