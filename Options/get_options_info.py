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

def CalculateGreeksOTMPuts(strike_price, current_price, days_to_expiry, implied_volatility):
    # Will be used for Credit Spreads Bull Put
    interest_rate = 0
    greeks = mibian.BS([current_price, strike_price, interest_rate, days_to_expiry], volatility=implied_volatility)
    return greeks

def CalculateDaysToExpiry(expiry):
    current_date = datetime.datetime.now()
    expiry_date = datetime.datetime.strptime(expiry, '%m/%d/%Y')
    delta = expiry_date - current_date
    days = delta.days
    return days

def ChangeImpVol(string):
    new_string = string[:-1] # will remove the % sign
    new_string = new_string.replace(',', '')
    return new_string

def GetOptionsGreeks(symbol, dates):
    calls = []
    puts = []
    greeks_list = []
    current_price = si.get_live_price(symbol)
    print("Options Greeks for", symbol.upper())
    for date in dates:
        print("\nAnalyzing data for expiry of", date)
        chain = op.get_options_chain(symbol, date=date)
        days_to_expiry = CalculateDaysToExpiry(date)
        calls_holder = chain['calls'] # dataframe
        puts_holder = chain['puts']
        new_puts = puts_holder[puts_holder.Strike < current_price]
        values = {
            'expiry': date,
            'values': []
        }
        i = 0.0
        size = len(new_puts.index)
        for key, item in new_puts.iterrows():
            item['Implied Volatility'] = float(ChangeImpVol(item['Implied Volatility']))
            greeks = CalculateGreeksOTMPuts(item['Strike'], current_price, days_to_expiry, item['Implied Volatility'])
            greeks_holder = {
                'strike': item['Strike'],
                'put_bid': item['Bid'],
                'put_ask': item['Ask'],
                'delta': utils.RoundValueDown(greeks.putDelta, 4),
                'theta': utils.RoundValueDown(greeks.putTheta, 4),
                'gamma': utils.RoundValueDown(greeks.gamma, 4),
                'vega': utils.RoundValueDown(greeks.vega, 4)
            }
            values['values'].append(greeks_holder)
            i += 1.0
            utils.UpdateProgress((i/size), '')
        greeks_list.append(values)
    return greeks_list

if __name__ == "__main__":
    dates = GetOptionsExpirationDates('tsla')
    greeks = GetOptionsGreeks('tsla', dates) 
    print(greeks[-1])
    print(len(greeks))