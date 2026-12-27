// Food photos from Unsplash (free to use under the Unsplash License), served from their CDN.
const PHOTOS = {
  hero: "1585937421612-70a008356fbe",
  banner: "1626777552726-4a6b54c97e46",
  "South Indian": "1625398407796-82650a8c135f",
  "North Indian": "1567337710282-00832b415979",
  Biryani: "1642821373181-696a54913e93",
  "Street Food": "1606491956689-2ea866880c84",
  Chinese: "1525755662778-989d0524087e",
  Healthy: "1512621776951-a57141f2eefd",
  Desserts: "1488477181946-6428a0291777",
  Seafood: "1559847844-5315695dadae",
};

// first match wins, so specific dishes come before broad words
const DISH_PHOTOS = [
  [/dosa/i, "1668236543090-82eba5ee5976"],
  [/idli|vada$|medu/i, "1630383249896-424e482df921"],
  [/upma|lemon rice|jeera rice|khichdi/i, "1603133872878-684f208fb84b"],
  [/thali/i, "1546833999-b9f581a1996d"],
  [/(veg|paneer) (dum )?biryani/i, "1642821373181-696a54913e93"],
  [/biryani/i, "1563379091339-03b21ab4a4f8"],
  [/dal|chole|bhature|paratha/i, "1567337710282-00832b415979"],
  [/paneer butter/i, "1631452180519-c014fe946bc7"],
  [/kadai paneer/i, "1589647363585-f4a7d3877b10"],
  [/pav|dabeli/i, "1606491956689-2ea866880c84"],
  [/puri|bhel|chaat/i, "1610192244261-3f33de3f55e4"],
  [/noodle|fried rice|manchurian|kung pao|chilli paneer/i, "1525755662778-989d0524087e"],
  [/paneer tikka salad|bowl/i, "1546069901-ba9599a7e63c"],
  [/salad/i, "1512621776951-a57141f2eefd"],
  [/halwa|chikki/i, "1517244683847-7456b63c5969"],
  [/jamun|rasmalai|custard|brownie/i, "1488477181946-6428a0291777"],
  [/butter chicken/i, "1565557623262-b51c2513a641"],
  [/chettinad|rogan/i, "1596797038530-2c107229654b"],
  [/kathi|roll/i, "1599487488170-d11ec9c172f0"],
  [/fish|crab/i, "1574484284002-952d92456975"],
  [/prawn/i, "1559847844-5315695dadae"],
];

function url(id, width) {
  return `https://images.unsplash.com/photo-${id}?auto=format&fit=crop&w=${width}&q=70`;
}

function photo(key, width = 600) {
  return url(PHOTOS[key] || PHOTOS.banner, width);
}

function dishPhoto(name, cuisine, width = 600) {
  const hit = DISH_PHOTOS.find(([re]) => re.test(name || ""));
  return hit ? url(hit[1], width) : photo(cuisine, width);
}
