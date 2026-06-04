import json
import os
import re
from difflib import SequenceMatcher
from config import SYNONYMS_FILE

DEFAULT_SYNONYMS = {
    # 1) Супермаркеты
    "Супермаркеты": [
        "Супермаркеты", "Супермаркет", "Супермркет", "Супер-маркет", "Супермаркетики",
        "Продуктовые магазины", "Продовольственные товары", "Продукты",
        "Гипермаркеты", "Гипермаркет", "Гупермаркет", "Продовольствие",
        "Магазин продуктов", "Магазинчик продуктов",
        "ошан", "ашан", "ashan", "auchan",
        "ошанчик", "auchan store", "ошанк",  # дополнительные искажённые названия
        "лента", "ЛЕНТА", "лента магазин", "ляента", "lenta", "lентa",
        "перекресток", "perekrestok", "перекрёсток", "перкресток", "perekrest",
        "дикси", "diksi", "дикси магазин", "dixy", "diksy",
        "пятерочка", "пятёрочка", "pyaterochka", "пятёрка", "5ка",
        "магнит", "magnit", "mag net", "магнитик", "mагнит",
        "spar", "спар", "cпaр", "спр",
        "metro", "метро", "метр", "metpo",
        "monetka", "монетка", "monettka",
        "victoria", "виктория", "wictoria",
        "bristol", "бристоль", "bristol store",
        "selgros", "сельгрос", "selgros cash&carry",
        "караван", "караван маркет",
        # добавляем ещё несколько логичных опечаток / вариантов
        "прдукты", "продкуты",  # опечатки
        "supermarket", "super market",
        "hypermarket", "gipermarket",  # ещё варианты
    ],

    # 2) АЗС
    "АЗС": [
        "АЗС", "Заправки", "Бензин", "ГСМ", "Нефтепродукты",
        "Запровки", "запрвка",  # опечатки
        "gas station", "gaz station", "gasstaton",  # английский вариант + опечатки
        "Роснефть", "Газпромнефть", "gazpromneft", "rosneft", "Рос нeфть",
        "Лукойл", "lukoil", "luko yl", "луко ил",
        "Shell", "Шелл", "shel",
        "BP", "British Petroleum", "british petroleom",
        "tatneft", "татнефть", "tat nef",
        "bashneft", "башнефть", "baschneft",
        "benz", "benzin",
        "дизель", "dizel",
        "solyarka", "солярка",
        "gasoil", "gasoil st",
        "kz station", "kz azs",  # фантазийные
        "fuel station", "fuel st",
    ],

    # 3) Рестораны и кафе
    "Рестораны и кафе": [
        "Рестораны", "Ресторан", "рестран", "ресторон", "Кафе", "Cafe", "cafe",
        "Фастфуд", "Фаст фуд", "Bары", "Бар", "Bap",  # опечатки
        "Пиццерии", "pizzeria", "pizza", "пицца", "picca",
        "Закусочные", "закусoчная", "Закусkа",
        "Доставка еды", "достaвка eды", "delivery food", "delivery eda",
        "Доставка ресторанов", "доставка блюд",
        "Кофейни", "Coffee", "coffee shop", "coffeeshop", "kofeinya",
        "KFC", "kfc", "K F C", "кефси", "кефси опечатка",
        "макдональдс", "mcdonalds", "mc donalds", "макдак", "макдаk",
        "burger king", "бургер кинг", "burgher king", "burgerking",
        "старбакс", "Starbucks", "Старбакс", "starbaks", "coffeesbux",
        "Харчевня", "харчовня", "harch",
        "Eat point", "еат поинт",
        "ресторанчики", "restoranchiki",
        "McCafe", "маккафе",
        "coffee house", "кофе хаус", "coffee haus",
        "gastrobar", "гастробар",
        "pub", "паб", "bar pub",
    ],

    # 4) Аптеки
    "Аптеки": [
        "Аптеки", "Аптека", "аптечка", "Аптечный", "Медицина", "Лекарства",
        "Здоровье", "Фармацевтика", "Медикаменты", "medikamenty", "farmacevtika",
        "Оптека", "apteka", "Аптека.ру", "aptekа.ru", "aptеkа ру",
        "Пилюли", "piluli", "Таблетки", "tabletkи",
        "36.6", "тридцать шесть и шесть", "36i6", "36/6",
        "горздрав", "gorzdrav", "гор здрав", "gorzdrav.ru",
        "Фармленд", "pharm land", "фармлэнд",
        "Здравсити", "zdravcity", "здровсити",
        "Rigla", "Ригла", "rig la",
        "pharmacy", "pharma shop",
        "lekker", "лек кeр",
        "antibiotics", "antibotics", # пример
        "витамины", "vitamins", "витаминчики",
        "opte4ka", "ап4ека",  # выдуманные опечатки
    ],

    # 5) Зоотовары
    "Зоотовары": [
        "Зоотовары", "зоотoвapы", "Животные", "Зоомагазины",
        "Зоотовары и услуги", "Ветеринария", "Корм для животных",
        "Petshop", "Петшоп", "pet shop", "pet shp",
        "Собаки", "кошки", "зоотовар",
        "Priut dlya zhivotnyh", "приют для животных", "zhy votnye",
        "открытки с животными", "zoopodarok", "зооподарок",
        "ветаптека", "вет клиника", "vet clinic",
        "домик для кота", "кошачий корм", "dog food", "catfood",
        "zooplus", "зоо плюс",
        "four paws", "четыре лапы", "4 лапы",
        "ВетОхрана", "zoo service", "pet store",
        "zoo товары", "zootovar",
        "kormozavr", "кормозавр",  # пример
        "зоокухня", "zoocook"
    ],

    # 6) Одежда и обувь
    "Одежда и обувь": [
        "Одежда", "одежка", "Обувь", "Бутики", "Шопинг", "Shopping", "Фэшн",
        "Магазины одежды", "Торговые центры", "ТОРГОВЫЙ ЦЕНТР", "TC", "tc shop",
        "ТЦ", "ТРЦ", "модная одежда", "моднявка", "fashion clothes",
        "odejda i obuv", "одежда и обув", "одеждаобувь",
        "H&M", "HM", "Эйчэндэм", "H and M",
        "Зара", "Zara", "Zара", "3apa",
        "Pull and Bear", "pull&bear", "пул энд беар",
        "Bershka", "бершка", "bersh ka",
        "Stradivarius", "стадивариус", "stradivari",
        "uniclo", "uniqlo", "юникло",
        "gloria jeans", "глория джинс", "gloriya dzhins",
        "adidas sportwear", "adidas fashion", # специально ещё
        "reebok shoes", "rеbok",
        "nike style", "nike clothes", "найк одежда",
        "lacoste", "лакост",
        "tom tailor", "том тейлор",
        "Sela", "села",
        "be free", "befree", "бифри",
    ],

    # 7) Электроника
    "Электроника": [
        "Бытовая техника", "Электроника", "Компьютеры", "Гаджеты",
        "Мобильные телефоны", "Цифровая техника", "Техника",
        "Связной", "svyaznoy", "Svyaznoy", "sвязной.ру",
        "Евросеть", "euroset", "euro set", "еврасеть",
        "М.Видео", "Mvideo", "М видео", "m видео",
        "DNS", "ДНС", "dee en es", "д н с",
        "Technopark", "Технопарк", "tehno park",
        "ЦИФРОБЫТ", "CIFROBYT", "cifrо-быт",
        "Эльдорадо", "eldorado", "эldоrado",
        "Media Markt", "медиа маркт", "media mark",
        "Sony center", "сони центр", "Sony centr",
        "Xiaomi store", "xiao mi", "сяоми магазин",
        "Samsung store", "самсунг", "sam sung", "samsng",
        "Apple Store", "эппл стор", "eppl store",
        "Mi.com", "mishop", "mish op",
        "компьютер юниверс", "computeruniverse", # случайные
        "megamart electronics", "электро маг", "electro market",
        "rozetka", "rozetka ua", "розетка",
    ],

    # 8) Развлечения
    "Развлечения": [
        "Кино", "Театры", "Игры", "Квесты", "Досуг",
        "Концерты", "Мероприятия", "Развлекательные центры", "Клубы",
        "Кинотеатр", "Музеи", "Цирк",
        "Stand-up", "Стендап", "stand up", "stendap",
        "караоке", "Парк аттракционов", "park attrakcionov",
        "Шоу", "show", "развлекательные шоу",
        "razvlecheniya", "razvlech",
        "imho club", "имхо клуб",
        "event hall", "ивент холл",
        "bowling", "боулинг", "bow ling",
        "бильярд", "billiard", "билярд",
        "circus", "cir cus", "циркус",
        "форум", "forum event",
        "фестиваль", "festival",
        "lan party", "лен пати", "gaming fest",
        "yolka show", "ёлка шоу", # иногда
        "night club", "ночной клуб", "n club",
        "уикенд", "weekend activity", "weekend event",
    ],

    # 9) Путешествия
    "Путешествия": [
        "Авиабилеты", "Ж/д билеты", "Отели", "Туризм", "Гостиницы",
        "Круизы", "Аренда жилья", "Авиаперелёты", "Билеты на самолёт",
        "Travel", "Trip", "Booking", "Букинг", "Airbnb", "air bnb",
        "Туристические агентства", "Туркомпания", "travel agency",
        "TUI", "ТУИ", "thui",
        "Tez Tour", "Teztour", "tez tur",
        "путешествия", "traveling", "puteshestviya", "viaje", "voyage",
        "агентство", "agentstvo", "tour operator",
        "expedia", "экспедия", "ex pedia",
        "skyscanner", "скайсканнер", "sky сканер",
        "островок", "ostrovok", "остр вок",
        "travellata", "травеллата",
        "sletat ru", "слетать.ру", "слетатьру",
        "booking com", "buking kom",  # расширяем
        "one two trip", "onetwotrip",
    ],

    # 10) Такси
    "Такси": [
        "Такси", "Перевозки", "Каршеринг", "Аренда автомобилей",
        "Таксомоторные компании", "Грузовое такси",
        "yandex taxi", "яндекс такси", "yandeks taxi", "get taxi", "gettaxi",
        "uber", "убер", "u ber",
        "Такси Везёт", "Такси Мегаполис", "Такси.ру",
        "таксист", "taxist", "taxi driver",
        "каршеринг делимобиль", "дельта мобиль",
        "car sharing", "карашеринг", "car shar ing",
        "rent a car", "прокат авто",
        "rentcar", "ренкар",
        "maxim", "максим", "taximaxim",
        "bombila", "бомбила", "бомбилы", # разговорный
        "минималки", "минималка taxi",
        "vtaxi", "bee taxi",
        "delivery club", "деливери (не совсем такси, но бывает)",
        "своя машина", "плата за бензин" # иногда люди путаются
    ],

    # 11) Яндекс Лавка
    "Яндекс Лавка": [
        "Яндекс Лавка", "Лавка", "Доставка Яндекс Лавка", "Продукты из Яндекс Лавки",
        "yandex lavka", "yandexlavka", "яндекславка",
        "yаndex lavka", "yandeks lavkа", "yan lavk",
        "lavka yandex", "лавка яндекс",
        "яндекс магазин", "yan deckc lav",
        "y-lavka", "ylavka",
        "ya-lavka",
        "yandex grocery", "яндекс гросери",
        "едакси (ошибка)", "lavk app",
        "dark store", "darc stоre",
        "shop & go yandex", "шаp & go",
    ],

    # 12) Яндекс Маркет
    "Яндекс Маркет": [
        "Яндекс Маркет", "Маркет", "Интернет-магазин Яндекс", "Товары Яндекс",
        "yandex market", "yandexmarket", "яндексмаркет",
        "y market", "ya market",
        "яндекс маркетплейс", "market place",
        "маркетплейс", "market pleas",
        "я.market", "ymarket",
        "беру ру (устаревшее)", "beru ru", "беруру",
        "алик", "алиэкспресс (иногда путают)", # случайно
        "ozon yandex (путаница)",
        "vse chto ugodno"
    ],

    # 13) Яндекс Такси
    "Яндекс Такси": [
        "Яндекс Такси", "Такси Яндекс", "Я.Такси",
        "yandex taxi", "yataxi",
        "yan taksi", "yand taksi", "yandextaksi",
        "taxi yandex", "такси yandex",
        "яндекс.такси", "yandex.taxi",
        "yan taxi", "yantaxi",
        "яндекс go", "yandex go", "яндексго",
        "go yandex", "gо yand ex"
    ],

    # 14) Яндекс Еда
    "Яндекс Еда": [
        "Яндекс Еда", "Еда Яндекс", "доставка еды Яндекс",
        "yandex eda", "yandeks eda", "yanedex eda", "ЯЕда", "ya eda", "y eda",
        "y.eда", "yeda", "y eda app",
        "яндекс еда доставка", "yandexfood", "yandex food",
        "eats yandex", "eat yandex",
        "y ed@",
        "яндекс шеф", "yandex chef", # выдумка
    ],

    # 15) Яндекс Путешествия
    "Яндекс Путешествия": [
        "Яндекс Путешествия", "Туры Яндекс", "Авиабилеты Яндекс", "Гостиницы Яндекс",
        "yandex travel", "yan travel", "яндекс тревел",
        "Яндекс Тур", "yandex tur",
        "yan tur", "y travel",
        "puteshestviya yandex", "yand putesh",
        "trip yandex", "travel.yandex",
        "авиабилет яндекс", "гдe спать от yandex",
        "yandex gorя", # смешная опечатка
    ],

    # 16) Яндекс Авто
    "Яндекс Авто": [
        "Яндекс Авто", "Яндекс Драйв", "Яндекс Каршеринг",
        "Yandex Drive", "yadrive", "yan drive",
        "yandex avto", "яндекс aвто", "ya auto",
        "auto yandex", "авто яндекс",
        "ya car", "y car",
        "yandex car", "ян декс кар",
        "drivex", "drive x", # выдумка
        "yand ride", "yand rid",
    ],

    # 17) Детские товары
    "Детские товары": [
        "Детские товары", "Игрушки", "Детские магазины", "Товары для детей", "Детские вещи",
        "detskie tovary", "det tovar",
        "Detsky mir", "Детский мир", "дет мир",
        "Карапузик", "karapuzik", "kara puzik",
        "Mothercare", "Мазекея", "маzеkея", "mazekeya",
        "Bebimarket", "бебимаркет",
        "kinder store", "kinder stor",
        "дети.ру", "deti ru",
        "huggies", "pampers", # иногда
        "lego", "лего", "лог",
        "fashion baby", "baby fashion",
        "одежда для детей", "детская одежда",
        "fidget toys", "фиджет тойс",
        "куклы", "kук lы",
        "машинки", "toy cars", "toy c@rs",
    ],

    # 18) Фитнес и спорт
    "Фитнес и спорт": [
        "Фитнес", "Спорт", "Спортивные магазины", "Спортивные товары",
        "Фитнес-клубы", "Тренажёрные залы",
        "спорттовары", "sporttovary", "spo rt tovar",
        "decathlon", "декатлон", "дек atl on",
        "Спортмастер", "sportmaster", "sport master", "спотмастер",
        "adidas", "adidas store", "adid as", "adeedas",
        "reebok", "re bok", "ribok",
        "nike", "nike store", "найк", "ni ke",
        "puma", "puma store", "пума",
        "under armour", "андер армор", "under armor",
        "gym", "jim", "жим",
        "workout", "воркаут", "ворка ульт",
        "протеин", "protein", "спортивное питание", "sport pit",
        "crossfit", "кросс фит", "cross fit",
        "boks", "boxing", "бокс",
        "tennis", "теннис", "tenic",
        "soccer", "футбол", "foot ball",
        "basketball", "баскетбол", "basket ball"
    ],

    # 19) Дом и ремонт
    "Дом и ремонт": [
        "Дом", "Ремонт", "Строительные магазины", "Строительные материалы",
        "Интерьер", "Мебель", "Хозтовары",
        "Leroy Merlin", "Леруа Мерлен", "лера мерлен", "лируа мерлен",
        "OBI", "obi", "ОбИ", "оби строй",
        "Касторама", "Castorama", "кастораме",
        "dom i remont", "дом и ремнт", "remont kv", "ремонт квартир",
        "ikea", "икеа", "ик еа", "ике я",
        "hoff", "хофф", "hof store", "hoffstore",
        "baucenter", "бауцентр",
        "maxidom", "максидом", "maxid om",
        "petrovich", "петрович", "петрович строй",
        "stroylandia", "стройландия",
        "голд ремонт", "gold remont",
        "ребелло", "rebello", # выдумка
        "santehnika", "сантехника", "santech nika",
        "electrica", "электрика", "электротовары",
        "обои", "wallpapers", "wall paper",
        "отделка", "otdelka",
    ],

    # 20) Автоуслуги
    "Автоуслуги": [
        "Автоуслуги", "Авто услуги", "Автосервис", "Автосервисы",
        "Сервис авто", "Сервис автомобиля", "Техобслуживание авто", "ТО авто",
        "Шиномонтаж", "Мойка авто", "Автомойка",
        "auto service", "car service", "car wash", "tire fitting",
    ],

    # 21) Автотовары
    "Автотовары": [
        "Автотовары", "Автозапчасти", "Шины и диски", "Автомагазины",
        "Аксессуары для авто",
        "Auto goods", "auto zapchasti", "авто запчасти",
        "Exist", "Экзист", "экzист",
        "Автодок", "autodoc", "auto doc",
        "Та ру", "taa ru", "taru avto",
        "avto dlya vas", "авто для вас",
        "tyres", "tires", "tyers", "резина",
        "автомаркет", "auto market", "autoshop",
        "emex", "emex ru", "e mex",
        "avito auto", "авито авто", "авито запчасти",
        "autoz", "автоз",
        "kolesa darom", "колёса даром", "koleso d",
        "шинный", "shinn y", # выдумка
        "масла", "oil for auto", "oil change",
    ],

    # 21) Книги и канцелярия
    "Книги и канцелярия": [
        "Книги", "Канцелярия", "Магазины книг", "Книжные магазины", "Товары для офиса",
        "book store", "buk store", "bookstore", "book stоre",
        "Читай-город", "Лабиринт", "лабиринт", "labirint", "chitai gorod",
        "Буквоед", "буквоед", "buk voed",
        "OZON книги", "озон книги", "ozon knigi", "books ozone",
        "reader store", "ridero", "rydero",
        "skribent", "скрибент", # выдумка
        "канцтовары", "kanc tovary", "канцелярка", "kan cel",
        "office store", "o ffice stor", "offic",
        "printer paper", "бумага для принтера",
        "манга", "manga", "комиксы", "comics",
        "подручники", "учебники", "uchebniki", # опечатка
        "e-library", "электронная библиотека", "electronic library",
        "книжка", "booka",
        "typyashka" # полная фантазия
    ],

    # 22) Косметика и парфюмерия
    "Косметика и парфюмерия": [
        "Косметика", "Косметикс", "cosmetix", "Парфюмерия", "парфюм", "parfyum", "парфум",
        "Салоны красоты", "Магазины косметики", "Макияж", "makeup", "мейкап",
        "Sephora", "Сефора", "s e p hora",
        "Летуаль", "Л'Этуаль", "letoile", "letual",
        "Rive Gauche", "Рив Гош", "riev gosh",
        "Gold Apple", "Золотое яблоко", "gold apple store",
        "косметик", "косметикс", "cosmetics", "cost emics",
        "лаки для ногтей", "laki dlya n",
        "бальзам", "balsam hair",
        "крем", "cream", "krеm",
        "духи", "ду хи", "duhi",
        "molекула", "molekula perfum",
        "ifroshe", "yves rocher", "ив роше",
        "estee lauder", "эсте лаудер",
        "shiseido", "шисейдо",
        "loreal", "лореаль", "lo real",
        "nyx", "никас", # выдумка
        "the body shop", "зе боди шоп",
    ],

    # 23) Интернет-услуги
    "Интернет-услуги": [
        "Интернет", "Хостинг", "VPN", "ВПН", "Облачные сервисы", "Подписки на интернет-сервисы",
        "hosting", "hoster", "vps", "vds",
        "Cloud services", "OneDrive", "Google Drive",
        "Dropbox", "дропбокс", "drp box",
        "Cloud Mail.ru", "облако mailru", "mail ru cloud",
        "трансфер файлов", "transfer files", "file transfer",
        "GitHub pages", "гитхаб пейдж",
        "aws", "amazon web services", "амазон веб сервис",
        "yandex cloud", "яндекс клауд",
        "киберфолдинг", # выдумка
        "mega nz", "мега нз",
        "proxy server", "прокси",
        "domain name", "домен нейм",
        "ssl", "ссл",
        "registrator", "регистратор доменов",
        "cloudflare", "клауд фларе",
        "digital ocean", "диджитал оушен",
    ],

    # 24) Разные услуги
    "Разные услуги": [
        "Юридические услуги", "Образовательные курсы", "Обучение",
        "Онлайн-курсы", "Переводы", "Платные сервисы",
        "Consulting", "консалтинг", "бухгалтерия",
        "переводчик", "translation services",
        "репетитор", "tutor", "turor",
        "юридическая помощь", "адвокат", "нотариус",
        "hr service", "эйчар сервис", "подбор персонала",
        "маркетинг услуги", "marketing services",
        "SMM", "эс эм эм",
        "SEO", "сео", "search engine optimization",
        "дизайн интерьера", "design interior",
        "web design", "веб дизайн", "web-дизайн",
        "event agency", "ивент агентство",
        "photo studio", "фотостудия", "фото студия",
        "repair phone", "ремонт телефонов", "repair smarthone",
        "администрирование", "админка",
        "логистика", "logistics", "cargo service",
        "digital consulting", "цифровой консалтинг",
    ],

    # 25) Подписки на онлайн-сервисы
    "Подписки на онлайн-сервисы": [
        "Netflix", "Нетфликс", "Netfliх", "Нефликс",
        "Spotify", "Спотифай", "spotyfy", "споти фай",
        "YouTube Premium", "yt premium", "ютуб премиум", "y t prem",
        "Apple Music", "эпл мьюзик", "apple musick", "эп пл",
        "Amazon Prime", "Амазон Прайм", "amazon primevideo", "ama zon prime",
        "Okko", "Окко", "окко тв",
        "ivi", "иви", "ivi.ru",
        "кинопоиск", "КиноПоиск HD", "кинопоиск hd", "kinopoisk",
        "yandex plus", "Яндекс Плюс", "yandex +", "яндекс+",
        "hulu", "хулу", "huly",
        "disney plus", "disney+", "дисней плюс",
        "hbomax", "hbo max", "h bo max",
        "megogo", "мегого", "mega go",
        "Apple TV+", "apple tv plus", "эпл тв+",
        "paramount plus", "парамонт плюс",
        "start ru", "start.ру",
    ],

    # 26) Телеком-операторы
    "Телеком-операторы": [
        "Сотовая связь", "операторы связи", "телеком-операторы",
        "МТС", "mts", "мтс", "mt c",
        "Мегафон", "megafon", "мега фон", "мeгафон",
        "Билайн", "beeline", "bee line", "b linе",
        "Tele2", "Теле2", "tele dva", "теле 2",
        "Ростелеком", "rostelecom", "ростел", "rost телеком",
        "тариф", "тарифы мобильной связи", "tarif mob svyaz",
        "yota", "йота", "yоta",
        "skylink", "скай линк",
        "WiFi router", "вай фай роутер",
        "gsm", "2g", "3g", "4g", "5g", "lte",
        "мобильный интернет", "mobile internet",
        "sim-карта", "сим карта", "sim card",
        "оператор store", "офис оператора",
        "ussd команды", "ussd code"
    ],

    # 27) Фастфуд
    "Фастфуд": [
        "Фастфуд", "фаст фуд", "fastfood",
        "шаурма", "шаверма", "донер", "doner kebab", "донер кебаб",
        "kebab", "KFC", "kfc", "кефси",
        "макдональдс", "мак", "mcdonalds", "mc don ald s",
        "burger king", "бургр кинг", "bur ger king",
        "carls jr", "карлс джуниор", "carl`s junior",
        "сабвэй", "subway", "sabway", "sub wai",
        "wendys", "вендис",
        "papa johns", "папа джонс", "papa jons",
        "dominos", "dominо`s", "доминос",
        "хесбургер", "hesburger", "hes burger",
        "fry box", "фрай бокс", # выдумка
        "taco bell", "тако белл", "tacco bel",
        "krispy kreme", "криспи крем", "kri spy krem",
        "pizza hut", "пицца хат", "pitstsa hat",
        "Алаверды", "ал авер ды" # выдумка
    ]
}


def load_synonyms():
    if not os.path.exists(SYNONYMS_FILE):
        save_synonyms(DEFAULT_SYNONYMS)
        return DEFAULT_SYNONYMS
    try:
        with open(SYNONYMS_FILE, "r", encoding="utf-8") as f:
            synonyms = json.load(f)
        if _looks_like_mojibake(synonyms):
            save_synonyms(DEFAULT_SYNONYMS)
            return DEFAULT_SYNONYMS
        return synonyms
    except (OSError, json.JSONDecodeError, TypeError):
        save_synonyms(DEFAULT_SYNONYMS)
        return DEFAULT_SYNONYMS

def save_synonyms(syn):
    with open(SYNONYMS_FILE, "w", encoding="utf-8") as f:
        json.dump(syn, f, ensure_ascii=False, indent=2)


def _looks_like_mojibake(synonyms) -> bool:
    markers = ("РЎ", "Рђ", "Рџ", "Р ", "Рљ", "СЃ", "СЂ", "С‚", "СЊ", "вњ", "рџ")
    checked = 0
    for main_cat, sub_list in synonyms.items():
        for value in [main_cat, *sub_list[:20]]:
            if any(marker in value for marker in markers):
                return True
            checked += 1
            if checked >= 200:
                return False
    return False


def _normalize(value: str) -> str:
    value = value.strip().lower().replace("ё", "е")
    value = re.sub(r"[^0-9a-zа-я]+", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def _compact(value: str) -> str:
    return _normalize(value).replace(" ", "")


def _similarity(query: str, candidate: str) -> float:
    if not query or not candidate:
        return 0.0

    query_compact = query.replace(" ", "")
    candidate_compact = candidate.replace(" ", "")
    scores = [
        SequenceMatcher(None, query, candidate).ratio(),
        SequenceMatcher(None, query_compact, candidate_compact).ratio(),
    ]

    query_words = set(query.split())
    candidate_words = set(candidate.split())
    if query_compact in candidate_words or candidate_compact in query_words:
        scores.append(0.96)
    elif min(len(query_compact), len(candidate_compact)) >= 4 and (
        query_compact in candidate_compact or candidate_compact in query_compact
    ):
        scores.append(0.96)

    return max(scores)


def find_main_category(user_input: str) -> str:
    synonyms = load_synonyms()
    original_input = user_input.strip()
    user_input_clean = _normalize(original_input)

    if not user_input_clean:
        return original_input

    # Сначала проверяем точные совпадения
    for main_cat, sub_list in synonyms.items():
        if user_input_clean == _normalize(main_cat):
            return main_cat

    # Затем проверяем синонимы
    for main_cat, sub_list in synonyms.items():
        for synonym in sub_list:
            if user_input_clean == _normalize(synonym):
                return main_cat

    best_category = None
    best_score = 0.0
    for main_cat, sub_list in synonyms.items():
        candidates = [main_cat, *sub_list]
        for candidate in candidates:
            score = _similarity(user_input_clean, _normalize(candidate))
            if score > best_score:
                best_score = score
                best_category = main_cat

    compact_len = len(_compact(user_input_clean))
    cutoff = 0.82 if compact_len <= 4 else 0.76
    if best_category and best_score >= cutoff:
        return best_category

    # Если не нашли - возвращаем обработанный ввод
    return original_input.capitalize()


def suggest_categories(user_input: str, candidates, limit: int = 5, min_score: float = 0.52):
    query = _normalize(user_input)
    if not query:
        return []

    mapped_query = _normalize(find_main_category(user_input))
    unique_candidates = []
    seen = set()
    for candidate in candidates:
        clean = str(candidate).strip()
        key = clean.lower()
        if clean and key not in seen:
            seen.add(key)
            unique_candidates.append(clean)

    ranked = []
    for candidate in unique_candidates:
        candidate_norm = _normalize(candidate)
        candidate_main = _normalize(find_main_category(candidate))
        score = max(
            _similarity(query, candidate_norm),
            _similarity(query, candidate_main),
            _similarity(mapped_query, candidate_norm),
            _similarity(mapped_query, candidate_main),
        )
        if score >= min_score:
            ranked.append((score, candidate))

    ranked.sort(key=lambda item: (-item[0], item[1].lower()))
    return [candidate for _, candidate in ranked[:limit]]
