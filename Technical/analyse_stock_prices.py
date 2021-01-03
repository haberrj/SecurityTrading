#!/usr/bin/python3

# Author: Ron Haber
# Date 3.1.2020
# This script will grab individual stock price and determine which stocks are currently in an uptrend

import os, sys
import json, csv
import pandas as pd 
import numpy as np 
import argparse
import yahoo_fin.stock_info as si
import yfinance as yf

# Consider linear regression https://stackoverflow.com/questions/10048571/python-finding-a-trend-in-a-set-of-numbers
# Or consider least squares

parser = argparse.ArgumentParser(description="Retrieves technical analysis data (prices trends)")
parser.add_argument("-d", "--direc", type=str, required=True, help="The relevant directory")

args = parser.parse_args()
direc = str(args.direc)

def GetCompanies(company_csv):
    # fundamental_sorted_analysis.csv
    df = pd.read_csv(company_csv)
    companies = list(df['symbol'])
    return companies

def GetPreviousPriceData(symbol):
    df = si.get_data(symbol)
    # Will base it off of the close price
    relevant_prices = list(df['close'])
    amount_of_previous_data = 5 * 253 # approx last 5 years worth of data
    if(len(relevant_prices) < amount_of_previous_data):
        amount_of_previous_data = len(relevant_prices)
    price_data = relevant_prices[(-1* amount_of_previous_data):]
    return price_data

def LinearRegression(data):
    # linear regression creating a line equation that can be presumed to be the line of best fit
    # More info: https://en.wikipedia.org/wiki/Least_squares
    X = range(len(data))
    N = len(X)
    Sx = Sy = Sxx = Syy = Sxy = 0.0
    for x, y in zip(X, data):
        Sx = Sx + x
        Sy = Sy + y
        Sxx = Sxx + x * x
        Syy = Syy + y * y
        Sxy = Sxy + x * y
    det = Sxx * N - Sx * Sx
    slope = (Sxy * N - Sy * Sx)/det
    offset = (Sxx * Sy - Sx * Sxy)/det
    return slope, offset

def Derivative(data):
    output = []
    for i in range(2, len(data)-1):
        derivative = data[i] - data[i-1]
        output.append(derivative)
    return output

def ExtrapolateLinReg(m, b, data_size):
    output = []
    for i in range(0, data_size):
        val = m*i + b
        output.append(val)
    return output

def DoubleExponentialSmoothing(series, alpha=0.005, beta=0.005):
    """
    Given a series and alpha, return series of smoothed points
    Initialization: 
    S_1 = y_1, 
    b_1 = y_2 - y_1, 
    F_1 = 0, F_2 = y_1
    level, S_t = alpha*y_t + (1-alpha)*(S_t-1 + b_t-1)
    trend, b_t = beta*(S_t - S_t-1) + (1-beta)*b_t-1
    forecast, F_t+1 = S_t + b_t
    forecast, F_t+m = S_t + m*b_t
    result[len(series)] is the estimate of series[len(series)]
    Inputs
        series: series to analyse
        alpha : smoothing constant. 
                When alpha is close to 1, dampening is quick. 
                When alpha is close to 0, dampening is slow
        beta  : smoothing constant for trend
        return_all : if 1 return both original series + predictions, if 0 return predictions only
    Outputs
        moving average
    https://towardsdatascience.com/forecasting-stock-prices-using-exponential-smoothing-b37dfe54e8e9
    """
    result = [0, series[0]]   
    level = series[0]
    trend = series[1] - series[0]
    for n in range(1, len(series)-1):            
        if n >= len(series): # we are forecasting
            m = n - len(series) + 2
            result.append(level + m*trend) # result[len(series)+1] is the estimate of series[len(series)+1]
        else:
            value = series[n]
            last_level, level = level, alpha*value + (1-alpha)*(level+trend)
            trend = beta*(level-last_level) + (1-beta)*trend
            result.append(level+trend)
    return result

def WriteNewCSV(info, output_csv_file):
    keys = list(info[0].keys())
    with open(output_csv_file, 'w') as updated:
        writer = csv.DictWriter(updated, keys)
        writer.writeheader()
        writer.writerows(info)
    return output_csv_file

def TechAnalysisAlgorithm(symbol):
    price_data = GetPreviousPriceData(symbol)
    price_ema = DoubleExponentialSmoothing(price_data)
    ema_deriv = Derivative(price_ema)
    slope, coeff_offset = LinearRegression(ema_deriv)
    return slope

def GetSortedInfo(filename):
    df = pd.read_csv(filename)
    values = df.T.to_dict().values() # converts to a list of dicts
    output = []
    for item in values:
        if(int(item['intrinsic_worth']) == 1):
            output.append(item)
    return output

def FillOutInfo(details):
    i = 0.0
    size = float(len(details))
    for row in details:
        symbol = row['symbol']
        UpdateProgress((i/size), symbol)
        info = RequestInfo(symbol)
        row['name'] = info['name']
        row['sector'] = info['sector']
        row['industry'] = info['industry']
        row['peg'] = info['peg'] # This is a fundamental but rather than request everything separately do it in one place
        row['trend'] = info['trend']
        i += 1.0
    return list(details)

def RequestInfo(symbol):
    symbol = str(symbol).upper()
    ticker = yf.Ticker(symbol)
    full_info = ticker.info
    trend = TechAnalysisAlgorithm(symbol) * (10**6) # Since the numbers get very small otherwise
    details = {
        'name': full_info['longName'],
        'industry': full_info['industry'],
        'sector': full_info['sector'],
        'peg': full_info['pegRatio'],
        'trend': trend
    }
    return details

def UpdateProgress(progress, symbol):
    bar_length = 25
    status = ""
    if progress < 0:
        progress = 0
        status = "Halt...\r\n"
    if progress >= 1:
        progress = 1
        status = "Done...\r\n"
    block = int(round(bar_length*progress))
    text = "\rPercent Complete: [{0}] {1}% {2}".format( "#"*block + "-"*(bar_length-block), progress*100, symbol, " ",status)
    sys.stdout.write(text)
    sys.stdout.flush()

if __name__ == "__main__":
    input_csv = direc + 'analysis.csv'
    stock_info = GetSortedInfo(input_csv)
    print("Completing data collection and computing technical analysis...")
    fixed = FillOutInfo(stock_info)
    output_csv = direc + 'intrinsic_tech_analysis.csv'
    output = WriteNewCSV(fixed, output_csv)
    print("Completed data collection and technical analysis")