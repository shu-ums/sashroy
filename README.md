# Sashroy (সাশ্রয়)

A website that helps households in Bangladesh find energy efficient appliances, compare them, and estimate what they would save on electricity.

Live site: https://shu-ums.github.io/sashroy/

## Updating it

The page is `index.html`. Electricity rates are in `S` near the bottom.

Products and prices are in `data/products.json`. GitHub Actions updates that file every day at about 4:17 AM Dhaka time by running `scripts/update_products.py`, and the site republishes itself. To run it sooner, open **Actions > Update products > Run workflow**. Each run's page lists what changed and what couldn't be read.

The update:

- rechecks the price, discount and stock of every listed product, and hides ones that are sold out or removed (they return if restocked)
- opens the shop pages in `LISTINGS` and adds BLDC fans, LED bulbs, inverter ACs (1 and 1.5 ton) and inverter fridges it hasn't seen
- waits for a second run before accepting a price change of more than 35%
- hides a product if its shop can't be read for 14 days
- follows each shop's `robots.txt`, and doesn't work around shops that block automated visits

Product pictures are drawn by `art()` in `index.html`: each brand has its own background (`BRANDS`), new brands get one automatically, and details such as a light kit or two doors come from the product's name. The product is drawn in its real colour, stored as `color` in `data/products.json`. New products get theirs from the shop's text or photo (`scripts/photo_colour.py`); correct a wrong one by editing `color` to one of the names in `COL`.

To add another shop, add its category page to `LISTINGS` and its address to `SHOPS` in `index.html`.

Sources are listed in the About section of the site.
