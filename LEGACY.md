# Stock Analysis

This image is based on Python 3 and will output various csv files with fundamental analysis for various stocks.

Outputs:
-------
- analysis.csv: This file contains all stock data with the respective valuation. (There is known missing data for name, sector, industry)
- intrinsic_tech_analysis: This file is the output with all found intrinsically valuable stocks with tech analysis

    **only-fundamental tag**
        - final_sorted_analysis.csv: This file is the output with all found intrinsically valuable stocks (no technical data)
- Stock_Data: Directory with individual directories with stock data for each stock that was collected
- Industry_Data: Directory with generated csv files with data sorted by industry for better comparison
- companies.csv: a list of all of the companies that were collected from the scraper

*All valuations come from Yahoo Finance and must be used at the user's own risk*

*Technical Analysis is now supported and written as the trend value in the CSVs. However further analysis is recommended to be done by the user*

Requirements:
-------
- Internet Connection
- Docker installed
- Minimum 1Gb hard drive space

*Deprecated*
*The user must make a share folder (to be place under the -v tag in the run command) with two subfolders:*
- *Stock_Data*
- *Industry_Data*

Docker Instructions:
-------
BUILD
- docker build -f Dockerfile.legacy -t IMAGE_NAME .

RUN
- docker run -it --rm --name CONTAINER_NAME -v /location/of/usr/directory:/Stock_Docs haberrj/stock-analysis:DESIRED-TAG

*/location/of/usr/directory (note that there is no '/' after the directory) should be the parent folder that the user has the subfolders within*
