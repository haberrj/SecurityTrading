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
    max_future_date = current_date + relativedelta(months=+1) # one month out
    dates = []
    for date in string_dates:
        holder = datetime.datetime.strptime(date, '%B %d, %Y')
        if(current_date < holder < max_future_date): # only take relatively close date for now
            output = holder.strftime('%m/%d/%Y')
            dates.append(output)
    return dates

def CalculateGreeks(strike_price, current_price, days_to_expiry, implied_volatility):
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

def OptionsIteration(data_table, date, current_price, days_to_expiry, call_or_put):
    # call_or_put must be a string that is either call or put
    values = {
        'expiry': date,
        'values': []
    }
    i = 0.0
    size = len(data_table.index)
    for key, item in data_table.iterrows():
        item['Implied Volatility'] = float(ChangeImpVol(item['Implied Volatility']))
        greeks = CalculateGreeks(item['Strike'], current_price, days_to_expiry, item['Implied Volatility'])
        try:
            if(call_or_put == 'put'):
                greeks_holder = {
                    'strike': item['Strike'],
                    'name': item['Contract Name'],
                    'price': item['Last Price'],
                    'delta': utils.RoundValueDown(greeks.putDelta, 4),
                    'theta': utils.RoundValueDown(greeks.putTheta, 4),
                    'gamma': utils.RoundValueDown(greeks.gamma, 4),
                    'vega': utils.RoundValueDown(greeks.vega, 4)
                }
            else:
                greeks_holder = {
                    'strike': item['Strike'],
                    'name': item['Contract Name'],
                    'price': item['Last Price'],
                    'delta': utils.RoundValueDown(greeks.callDelta, 4),
                    'theta': utils.RoundValueDown(greeks.callTheta, 4),
                    'gamma': utils.RoundValueDown(greeks.gamma, 4),
                    'vega': utils.RoundValueDown(greeks.vega, 4)
                }
        except TypeError:
            continue
        values['values'].append(greeks_holder)
        i += 1.0
        utils.UpdateProgress((i/size), '')
    return values

def GetOptionsGreeks(symbol, dates):
    calls = []
    puts = []
    puts_greeks_list = []
    calls_greeks_list = []
    current_price = si.get_live_price(symbol)
    print('Current Price of', symbol.upper(), ':', current_price)
    print("Options Greeks for", symbol.upper())
    for date in dates:
        print("\nAnalyzing data for expiry of", date)
        puts_holder = op.get_puts(symbol, date=date)
        calls_holder = op.get_calls(symbol, date=date)
        days_to_expiry = CalculateDaysToExpiry(date)
        new_puts = puts_holder[puts_holder.Strike < current_price]
        new_calls = calls_holder[calls_holder.Strike < current_price]
        puts_values = OptionsIteration(new_puts, date, current_price, days_to_expiry, 'put')
        calls_values = OptionsIteration(new_calls, date, current_price, days_to_expiry, 'call')
        puts_greeks_list.append(puts_values)
        calls_greeks_list.append(calls_values)
    print('\n')
    return calls_greeks_list, puts_greeks_list
