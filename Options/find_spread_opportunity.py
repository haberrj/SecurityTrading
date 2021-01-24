#!/usr/bin/python3

# Author: Ron Haber
# Date 3.1.2020
# This script will look through the available options for a given stock
# and will look for the best possibilities for a credit spread.
# Will want to stay relatively low risk for now since 

import os, sys
import csv, json
import datetime
import haber_utils.utils as utils
import yahoo_fin.options as op, yahoo_fin.stock_info as si
import pandas as pd 
import get_options_info as goi
import argparse

parser = argparse.ArgumentParser(description="Find potential ideal credit spread opportunities")
parser.add_argument("-d", "--directory", type=str, required=True, help="The directory everything will be saved in")

args = parser.parse_args()
direc = str(args.directory)

def CreditRiskCalculation(buy_strike, sell_strike, buy_price, sell_price):
    # will assume amount is 1 for now
    max_risk = ((sell_strike - buy_strike) + (buy_price - sell_price)) * 100
    return max_risk

def CreditReturnCalculation(buy_price, sell_price):
    # amount will be 1 for now
    max_return = -1 * (buy_price - sell_price) * 100
    return max_return

def DebitReturnCalculation(buy_strike, sell_strike, buy_price, sell_price):
    max_return = ((sell_strike - buy_strike) - (buy_price - sell_price)) * 100
    return max_return

def DebitRiskCalculation(buy_price, sell_price):
    max_risk = (buy_price - sell_price) * 100
    return max_risk

def FindPutsPricesBasedOnDelta(options_data):
    # will grab the options in the ranges
    lower_delta = 0.08
    upper_delta = 0.27
    options_by_date = []
    for date in options_data:
        details = {
            'expiry': date['expiry'],
            'info': []
        }
        for val in date['values']:
            if(lower_delta <= (-1*val['delta']) <= upper_delta):
                details['info'].append(val)
            else:
                continue
        options_by_date.append(details)
    return options_by_date

def FindCallsPricesBasedOnDelta(options_data):
    # will grab the options in the ranges
    lower_delta = 0.70
    upper_delta = 0.95
    options_by_date = []
    for date in options_data:
        # print(date)
        details = {
            'expiry': date['expiry'],
            'info': []
        }
        for val in date['values']:
            if(lower_delta <= (val['delta']) <= upper_delta):
                details['info'].append(val)
            else:
                continue
        options_by_date.append(details)
    return options_by_date

def FindBestCreditSpreads(symbol, options_data):
    # Will compare only single spread puts to limit risk
    price_spread = 1
    options_matchings = []
    for date in options_data:
        size = len(date['info'])
        for i in range(price_spread, size):
            sell_price = date['info'][i]['price']
            buy_price = date['info'][i-price_spread]['price']
            sell_strike = date['info'][i]['strike']
            buy_strike = date['info'][i-price_spread]['strike']
            max_return = CreditReturnCalculation(buy_price, sell_price)
            max_risk = CreditRiskCalculation(buy_strike, sell_strike, buy_price, sell_price)
            deltas = max(date['info'][i]['delta'], date['info'][i-price_spread]['delta'])
            try:
                ratio = float(max_return)/float(max_risk)
            except ZeroDivisionError:
                max_risk = 1.0
                ratio = float(max_return)/float(max_risk)
            if(ratio >= 0.15): #10% return:risk
                sell_off = utils.RoundValueDown((0.9*max_return), 2)
                details = {
                    'symbol': symbol.upper(),
                    'expiry': date['expiry'],
                    'probability': str((1+deltas) * 100) + '%',
                    'buy_strike': buy_strike,
                    'sell_strike': sell_strike,
                    'approx_spread': utils.RoundValueDown((buy_price - sell_price),2),
                    'return': utils.RoundValueDown(max_return, 0),
                    'risk': utils.RoundValueDown(max_risk, 0),
                    'sell_off': sell_off,
                    'return_ratio': str(utils.RoundValueDown(sell_off/max_risk, 3) * 100) + '%'
                }
                options_matchings.append(details)
    return options_matchings

def FindBestDebitSpreads(symbol, options_data):
    # Will compare only single spread puts to limit risk
    price_spread = 2
    options_matchings = []
    for date in options_data:
        size = len(date['info'])
        for i in range(price_spread, size):
            sell_price = date['info'][i]['price']
            buy_price = date['info'][i-price_spread]['price']
            sell_strike = date['info'][i]['strike']
            buy_strike = date['info'][i-price_spread]['strike']
            max_return = DebitReturnCalculation(buy_strike, sell_strike, buy_price, sell_price)
            max_risk = DebitRiskCalculation(buy_price, sell_price)
            deltas = min(date['info'][i]['delta'], date['info'][i-price_spread]['delta'])
            try:
                ratio = float(max_return)/float(max_risk)
            except ZeroDivisionError:
                max_risk = 1.0
                ratio = float(max_return)/float(max_risk)
            if(ratio >= 0.15): #100% return:risk
                sell_off = utils.RoundValueDown((0.9*max_return), 2)
                details = {
                    'symbol': symbol.upper(),
                    'expiry': date['expiry'],
                    'probability': str((deltas) * 100) + '%',
                    'buy_strike': buy_strike,
                    'buy_price': buy_price,
                    'sell_strike': sell_strike,
                    'sell_price': sell_price,
                    'approx_spread': utils.RoundValueDown((buy_price - sell_price),2),
                    'return': utils.RoundValueDown(max_return, 0),
                    'risk': utils.RoundValueDown(max_risk, 0),
                    'sell_off': sell_off,
                    'return_ratio': str(utils.RoundValueDown(sell_off/max_risk, 3) * 100) + '%'
                }
                options_matchings.append(details)
    return options_matchings

def RunOptionsAnalysis(symbol):
    dates = goi.GetOptionsExpirationDates(symbol)
    calls_greeks, puts_greeks = goi.GetOptionsGreeks(symbol, dates)
    credit_output = RunCreditOptionsAnalysis(symbol, puts_greeks)
    debit_output = RunDebitOptionsAnalysis(symbol, calls_greeks)
    return credit_output, debit_output

def RunCreditOptionsAnalysis(symbol, greeks):
    options = FindPutsPricesBasedOnDelta(greeks)
    output = FindBestCreditSpreads(symbol, options)
    return output

def RunDebitOptionsAnalysis(symbol, greeks):
    options = FindCallsPricesBasedOnDelta(greeks)
    output = FindBestDebitSpreads(symbol, options)
    return output

def ReadChosenStocksCSV(stocks_csv):
    df = pd.read_csv(stocks_csv)
    stocks = list(df['symbol'])
    return stocks

def PickChosenStocks(direc, stocks_csv):
    stocks = ReadChosenStocksCSV(stocks_csv)
    current_date = (datetime.datetime.now().date()).strftime('%m_%d_%Y')
    written_docs = []
    base_direc = direc + 'Options_Data/'
    new_direc = utils.CreateNewDirec(base_direc, current_date)
    credit_direc = utils.CreateNewDirec(new_direc, 'Credit_Spreads')
    debit_direc = utils.CreateNewDirec(new_direc, 'Debit_Spreads')
    for symbol in stocks:
        try:
            credit_output, debit_output = RunOptionsAnalysis(symbol)
        except IndexError:
            continue
        credit_output_csv = symbol + '_credit_spread_analysis_' + current_date
        debit_output_csv = symbol + '_debit_spread_analysis_' + current_date
        try:
            written_docs.append(utils.WriteDictToCSV(credit_direc, credit_output, credit_output_csv))
            written_docs.append(utils.WriteDictToCSV(debit_direc, debit_output, debit_output_csv))
        except TypeError:
            continue
    return written_docs

if __name__ == "__main__":
    chosen = direc + 'chosen_stocks.csv'
    written_docs = PickChosenStocks(direc, chosen)
    print(written_docs)