#!/usr/bin/python3

# Author: Ron Haber
# Date 3.1.2020
# This script will look through the available options for a given stock
# and will look for the best possibilities for a credit spread

import os, sys
import csv, json
import haber_utils.utils as utils
import yahoo_fin.options as op, yahoo_fin.stock_info as si
import pandas as pd 
import get_options_info as goi 

def RiskCalculation(buy_strike, sell)