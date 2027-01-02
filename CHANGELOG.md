# Changelog

## [2.0.0-beta.1](https://github.com/jpawlowski/ha-electricity-prices/compare/v0.1.0...v2.0.0-beta.1) (2027-01-02)


### ⚠ BREAKING CHANGES

* **blueprints:** the blueprint inputs `memory_helper` and `waiting_helper` are gone.
* **service-actions:** `plan_charging` without an efficiency value draws about 15 % more from the grid for the same charge level, for example 41.6 instead of 36 kWh for a 60 kWh car from 20 to 80 %. For a car, set `charging_efficiency: 0.93`.
* `plan_battery` answers with the new plan. `plan_start`, `plan_end`, `includes_tomorrow`, `bands`, `charging` and `reason` are gone, and so is the field `charge_not_before`. The blueprint "Balcony battery" is replaced by "Home battery".
* name ratings alike and leave the time until a period open without one ([#49](https://github.com/jpawlowski/ha-electricity-prices/issues/49))
* drop what only served installs of tibber_prices ([#24](https://github.com/jpawlowski/ha-electricity-prices/issues/24))
* connect an account once and set up each of its homes in it ([#23](https://github.com/jpawlowski/ha-electricity-prices/issues/23))
* **api:** config entries store the provider, the account and the neutral home, and unique IDs start with the provider key. Remove the entry of a development instance and set it up again; no released version is affected.

### 🎉 What's new

* add a feed-in price for electricity you put into the grid ([#29](https://github.com/jpawlowski/ha-electricity-prices/issues/29)) ([5e80f13](https://github.com/jpawlowski/ha-electricity-prices/commit/5e80f13b20a35c276bcfacc1a04c3c188dfc7715))
* add a home battery with a recommendation, its plan and a blueprint ([#81](https://github.com/jpawlowski/ha-electricity-prices/issues/81)) ([87ed289](https://github.com/jpawlowski/ha-electricity-prices/commit/87ed2898e3b9f5419900f2b7e9ccab857ac6f56a))
* add an optional price forecast beyond the published prices ([#39](https://github.com/jpawlowski/ha-electricity-prices/issues/39)) ([7bbfe82](https://github.com/jpawlowski/ha-electricity-prices/commit/7bbfe82f27e0f757a01a579bd6e6d800ddfec93f))
* add ENTSO-E as a price source for nearly all of Europe ([#31](https://github.com/jpawlowski/ha-electricity-prices/issues/31)) ([02e6acc](https://github.com/jpawlowski/ha-electricity-prices/commit/02e6acc6edf940b9287edd7b7b009792b2646f85))
* add Nord Pool as a price source ([#33](https://github.com/jpawlowski/ha-electricity-prices/issues/33)) ([74715e2](https://github.com/jpawlowski/ha-electricity-prices/commit/74715e2d2517311d65176d26fea8528121d8668e))
* allow percentages on a subtotal of price components ([#30](https://github.com/jpawlowski/ha-electricity-prices/issues/30)) ([a1b7217](https://github.com/jpawlowski/ha-electricity-prices/commit/a1b7217ab7024b715bd0169dd9695076a4a823b8))
* **blueprints:** choose the dryer per load and plan with what your programs use ([#94](https://github.com/jpawlowski/ha-electricity-prices/issues/94)) ([0cbd7f8](https://github.com/jpawlowski/ha-electricity-prices/commit/0cbd7f89a72f595b2dc1fdbb378a10d6da21dba9))
* **blueprints:** count your own sun and let the forecast decide about waiting ([#99](https://github.com/jpawlowski/ha-electricity-prices/issues/99)) ([6fefdef](https://github.com/jpawlowski/ha-electricity-prices/commit/6fefdef479b374bae3c15970e6a7dcfe211cfe1c))
* **blueprints:** remember in the integration instead of in helpers ([#93](https://github.com/jpawlowski/ha-electricity-prices/issues/93)) ([a846aaf](https://github.com/jpawlowski/ha-electricity-prices/commit/a846aaf5c0dd23370cb37cf5bd268a175a001a40))
* **blueprints:** wait for tomorrow's prices before settling on a time ([#80](https://github.com/jpawlowski/ha-electricity-prices/issues/80)) ([9748dfb](https://github.com/jpawlowski/ha-electricity-prices/commit/9748dfbcb2da4331fe4fd2913a873c6d23b1b594))
* **cards:** draw the price forecast and tell the energy card apart ([#71](https://github.com/jpawlowski/ha-electricity-prices/issues/71)) ([c642e66](https://github.com/jpawlowski/ha-electricity-prices/commit/c642e661ffb3723a75e839fbcb6848ff05e9723a))
* **cards:** name an earlier cheap time before the cheapest one in the forecast details ([#55](https://github.com/jpawlowski/ha-electricity-prices/issues/55)) ([b60c2ac](https://github.com/jpawlowski/ha-electricity-prices/commit/b60c2acf8ef588ceb55933d5513520f17856522e))
* **cards:** name times in full in the forecast card ([#87](https://github.com/jpawlowski/ha-electricity-prices/issues/87)) ([aad11ba](https://github.com/jpawlowski/ha-electricity-prices/commit/aad11ba88507b18d0b7ac8c691ac72fcb258caea))
* **cards:** show a sensor of your choice beside the price on the now card ([#53](https://github.com/jpawlowski/ha-electricity-prices/issues/53)) ([aa22625](https://github.com/jpawlowski/ha-electricity-prices/commit/aa2262549960e584363ec5f5464193c3d7963a22))
* **cards:** show tomorrow's predicted prices in the forecast card's strips ([#104](https://github.com/jpawlowski/ha-electricity-prices/issues/104)) ([cee480c](https://github.com/jpawlowski/ha-electricity-prices/commit/cee480cc1791fdde0102c3b5f7217125ea73ce34))
* **config-flow:** ask for fees and taxes at the end of the setup with exchange prices ([#65](https://github.com/jpawlowski/ha-electricity-prices/issues/65)) ([87ad8e3](https://github.com/jpawlowski/ha-electricity-prices/commit/87ad8e37a5a1a4fbf8f3ab022721ed662f704353))
* **config-flow:** ask for the price zone first and explain each price source ([#56](https://github.com/jpawlowski/ha-electricity-prices/issues/56)) ([e23ff54](https://github.com/jpawlowski/ha-electricity-prices/commit/e23ff540f38e5ce584b89d62e9e713131aaaaf9f))
* **config-flow:** ask where a home moves to and replace one that is set up there ([#77](https://github.com/jpawlowski/ha-electricity-prices/issues/77)) ([758d114](https://github.com/jpawlowski/ha-electricity-prices/commit/758d114bb86fa3a4c32d402c525955edab3c0ad3))
* **config-flow:** fill in the official fees and taxes of each country ([#111](https://github.com/jpawlowski/ha-electricity-prices/issues/111)) ([3582a5b](https://github.com/jpawlowski/ha-electricity-prices/commit/3582a5bae64d7d5035f3f0c23c8d026ffae1d129))
* **config-flow:** fill in what the Energy dashboard knows of battery and feed-in ([#108](https://github.com/jpawlowski/ha-electricity-prices/issues/108)) ([a22b385](https://github.com/jpawlowski/ha-electricity-prices/commit/a22b385ab4b18a66d08051bf8f7202d5b63afe00))
* **config-flow:** help choose a price source during the setup ([#35](https://github.com/jpawlowski/ha-electricity-prices/issues/35)) ([795cb6a](https://github.com/jpawlowski/ha-electricity-prices/commit/795cb6a6021bc21f6fc6d04380e7c06bd6dbbd9d))
* **config-flow:** keep taxes and levies up to date and split price components by owner ([#120](https://github.com/jpawlowski/ha-electricity-prices/issues/120)) ([d35464c](https://github.com/jpawlowski/ha-electricity-prices/commit/d35464c554fdcba718859cd5b79064839d30f270))
* **config-flow:** move a home to another price source ([#36](https://github.com/jpawlowski/ha-electricity-prices/issues/36)) ([cfc4487](https://github.com/jpawlowski/ha-electricity-prices/commit/cfc448787f306d533a4e1b78d4948333168ebdb0))
* **config-flow:** take over the homes of tibber_prices ([#70](https://github.com/jpawlowski/ha-electricity-prices/issues/70)) ([0797467](https://github.com/jpawlowski/ha-electricity-prices/commit/0797467676edb113642ef09044a1b65f7c819161))
* **coordinator:** keep price levels calm where the average is near zero ([#63](https://github.com/jpawlowski/ha-electricity-prices/issues/63)) ([e7a74c4](https://github.com/jpawlowski/ha-electricity-prices/commit/e7a74c49449143fa2ceb18d922d7464c4bf39f33))
* enter what you pay as a list of price components, for every source ([#28](https://github.com/jpawlowski/ha-electricity-prices/issues/28)) ([7bafd5a](https://github.com/jpawlowski/ha-electricity-prices/commit/7bafd5a651016b272a6f3b8081c696d1a15e8598))
* import the complete Tibber Prices & Planning integration ([#15](https://github.com/jpawlowski/ha-electricity-prices/issues/15)) ([fe012af](https://github.com/jpawlowski/ha-electricity-prices/commit/fe012afba3b3e77fed90d4fc83d11f8caada9397))
* name tomorrow's best and peak price periods from the price forecast ([#105](https://github.com/jpawlowski/ha-electricity-prices/issues/105)) ([fbad452](https://github.com/jpawlowski/ha-electricity-prices/commit/fbad452bdc8ceaf72868866a1b2c1f1ae1b07c72))
* offer exchange prices as one source with services that stand in for one another ([#48](https://github.com/jpawlowski/ha-electricity-prices/issues/48)) ([51ff652](https://github.com/jpawlowski/ha-electricity-prices/commit/51ff652a6e963676e301e065234c247868fc6a7c))
* plan a small home battery and add a blueprint for balcony power plants ([#50](https://github.com/jpawlowski/ha-electricity-prices/issues/50)) ([479a377](https://github.com/jpawlowski/ha-electricity-prices/commit/479a377fedaeadaa96063f21c9ec5eb750574412))
* **sensor:** show how much of the consumption wind and sun are expected to cover ([#68](https://github.com/jpawlowski/ha-electricity-prices/issues/68)) ([51c809c](https://github.com/jpawlowski/ha-electricity-prices/commit/51c809cff697ce02a3357a42f216e615599359f4))
* **service-actions:** plan charging with the price forecast and count its losses ([#88](https://github.com/jpawlowski/ha-electricity-prices/issues/88)) ([20137d6](https://github.com/jpawlowski/ha-electricity-prices/commit/20137d6f0a3495425230911f4135660a14ccc6b2))
* **service-actions:** remember what appliance runs use and say what to expect ([#89](https://github.com/jpawlowski/ha-electricity-prices/issues/89)) ([ba89718](https://github.com/jpawlowski/ha-electricity-prices/commit/ba89718b0e5769cd6f1156bafe16fde7eae6b69d))
* set up several homes in one price zone and fetch its prices once ([#43](https://github.com/jpawlowski/ha-electricity-prices/issues/43)) ([0aaedb9](https://github.com/jpawlowski/ha-electricity-prices/commit/0aaedb961221bf84f5d4a2d4d5966b046f7e19fc))
* show the best times to feed in, and the feed-in price in the cards ([#38](https://github.com/jpawlowski/ha-electricity-prices/issues/38)) ([84f32d0](https://github.com/jpawlowski/ha-electricity-prices/commit/84f32d042aa40ed6cdbaea4e6de9aa8c42390005))
* smooth large price spikes and search by real prices ([#54](https://github.com/jpawlowski/ha-electricity-prices/issues/54)) ([7bb587c](https://github.com/jpawlowski/ha-electricity-prices/commit/7bb587caa5e685381725fe515896f45d7c142261))
* start a home with a constant price with the entities that say something ([#60](https://github.com/jpawlowski/ha-electricity-prices/issues/60)) ([746cc67](https://github.com/jpawlowski/ha-electricity-prices/commit/746cc67e019b77c9fd2c851e1f8b55e795ea6921))
* support contracts that bill by the hour ([#32](https://github.com/jpawlowski/ha-electricity-prices/issues/32)) ([c9c9b7b](https://github.com/jpawlowski/ha-electricity-prices/commit/c9c9b7b9648c9d7e43bf65c334a5c5ba14e70a20))
* use exchange prices from Energy-Charts with your own price components ([#26](https://github.com/jpawlowski/ha-electricity-prices/issues/26)) ([afb2f5c](https://github.com/jpawlowski/ha-electricity-prices/commit/afb2f5ce967b6e2d3cc5b54b457197fd75175989))
* use the tariff of an Octopus Energy Germany contract ([#27](https://github.com/jpawlowski/ha-electricity-prices/issues/27)) ([24f318b](https://github.com/jpawlowski/ha-electricity-prices/commit/24f318be39e5f804e340791ffb975f5324d5624b))


### ⚡ More reliable

* **coordinator:** sort prices into days and average the last 24 hours with fewer conversions ([#92](https://github.com/jpawlowski/ha-electricity-prices/issues/92)) ([57f51b8](https://github.com/jpawlowski/ha-electricity-prices/commit/57f51b8d201affb504bc8ebfd3daaf89b888158d))


### Code refactoring

* **api:** put every price source in its own folder behind one interface ([#19](https://github.com/jpawlowski/ha-electricity-prices/issues/19)) ([dc6c24a](https://github.com/jpawlowski/ha-electricity-prices/commit/dc6c24ad85f526e934ea8f9e54323f61fc693f27))
* **blueprints:** keep a start that was moved as the old one came due ([#102](https://github.com/jpawlowski/ha-electricity-prices/issues/102)) ([2478d4a](https://github.com/jpawlowski/ha-electricity-prices/commit/2478d4a1803529b5f7dcc008c8cf93af08dbfb3b))
* connect an account once and set up each of its homes in it ([#23](https://github.com/jpawlowski/ha-electricity-prices/issues/23)) ([c704d78](https://github.com/jpawlowski/ha-electricity-prices/commit/c704d78d50f6272e5ffc0457cbd9a56e1dcc9936))
* drop what only served installs of tibber_prices ([#24](https://github.com/jpawlowski/ha-electricity-prices/issues/24)) ([c7cb4a2](https://github.com/jpawlowski/ha-electricity-prices/commit/c7cb4a2263e5b92fa368b635f38f8180e722a50b))
* name ratings alike and leave the time until a period open without one ([#49](https://github.com/jpawlowski/ha-electricity-prices/issues/49)) ([756ffbd](https://github.com/jpawlowski/ha-electricity-prices/commit/756ffbd614cd4f2260ff18682de8eac2972cedbb))
