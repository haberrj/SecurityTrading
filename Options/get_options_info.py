#!/usr/bin/python3

# Author: Ron Haber
# Date 3.1.2020
# This script will grab options info for a give stock
# It will primarily be used for Credit Spreads
# Later I can add something for Iron Condor, Butterfly, Covered Calls, Cash Secured Puts, etc.

import os, sys
import json, csv
import haber_utils.utils as utils
import pandas as pd 
import yahoo_fin.options as op, yahoo_fin.stock_info as si
import mibian, datetime
from dateutil.relativedelta import *

def GetOptionsExpirationDates(symbol):
    string_dates = op.get_expiration_dates(symbol)
    current_date = datetime.datetime.now()
    # Will change the max date later for CCs or CSPs but for credit spreads keep the timeframe small
    max_future_date = current_date + relativedelta(months=+2) # two months out
    dates = []
    for date in string_dates:
        holder = datetime.datetime.strptime(date, '%B %d, %Y')
        if(current_date < holder < max_future_date): # only take relatively close date for now
            output = holder.strftime('%m/%d/%Y')
            dates.append(output)
    return dates

def GetOptionsGreeks(symbol, dates):
    calls = []
    puts = []
    current_price = si.get_live_price(symbol)
    for date in dates:
        chain = op.get_options_chain(symbol, date=date)
        calls_holder = chain['calls'] # dataframe
        puts_holder = chain['puts']
        # iterate or use vectorization for this part to find out of the money
        # puts, pick those and get the call price for that strike and other required
        # values


if __name__ == "__main__":
    print(GetOptionsExpirationDates('amd'))