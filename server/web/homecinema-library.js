(function () {
    'use strict';

    var TABS = [
        { label: 'Фильмы', sprite: 'movie', kinds: ['movie'], animation: false },
        { label: 'Сериалы', sprite: 'tv', kinds: ['tv'], animation: false },
        { label: 'Мультфильмы', sprite: 'cartoon', kinds: ['movie', 'tv'], animation: true, anime: false },
        { label: 'Аниме', sprite: 'anime', kinds: ['movie', 'tv'], animation: true, anime: true }
    ];
    var SORTS = [
        { label: 'По популярности', field: 'popularity' },
        { label: 'По дате выхода', field: 'date' },
        { label: 'По рейтингу', field: 'vote_average' }
    ];
    var ANIME_KEYWORD = '210024';
    var COMPONENT = 'homecinema-library';
    var SVG = 'http://www.w3.org/2000/svg';
    var IMAGE_PATH = /^\/[a-z0-9_.-]+$/i;

    function today() {
        var date = new Date();
        return [date.getFullYear(), date.getMonth() + 1, date.getDate()].map(function (part) {
            return String(part).padStart(2, '0');
        }).join('-');
    }

    function releaseDate(card, kind) {
        return (kind === 'tv' ? card.first_air_date : card.release_date) || '';
    }

    function defaults() {
        return { genres: [], country: '', yearFrom: '', yearTo: '', min: '', max: '',
            language: '', hideWatched: false };
    }

    function dateField(kind) {
        return kind === 'tv' ? 'first_air_date' : 'primary_release_date';
    }

    function query(tab, kind, filters, sort, page, cutoff) {
        var date = dateField(kind);
        var params = { page: page, include_adult: 'false',
            sort_by: (sort.field === 'date' ? date : sort.field) + '.desc' };
        if (tab.animation) {
            params.with_genres = '16';
            params[tab.anime ? 'with_keywords' : 'without_keywords'] = ANIME_KEYWORD;
        } else {
            params.without_genres = '16';
            if (filters.genres.length) params.with_genres = filters.genres.join('|');
        }
        if (filters.country) params.with_origin_country = filters.country;
        if (filters.yearFrom) params[date + '.gte'] = filters.yearFrom + '-01-01';
        var endYear = filters.yearTo && filters.yearTo + '-12-31';
        params[date + '.lte'] = endYear && endYear < cutoff ? endYear : cutoff;
        params['vote_count.gte'] = '1';
        params['vote_average.gte'] = filters.min || '0.05';
        params['vote_average.lte'] = filters.max || '9.95';
        if (filters.language) params.with_original_language = filters.language;
        return params;
    }

    function score(card, sort) {
        return sort.field === 'date' ? (card.release_date || card.first_air_date || '')
            : Number(card[sort.field]) || 0;
    }

    function createLibrary(app, openCard) {
        return function Library() {
            var component = this;
            var scroll = new app.Scroll({ over: true, mask: true, step: 280, end_ratio: 1.65 });
            var shell = element('section', 'hc-library');
            var header = element('header', 'hc-library__header');
            var carousel = element('div', 'hc-library__carousel');
            var tabs = element('div', 'hc-library__tabs');
            tabs.setAttribute('role', 'group');
            tabs.setAttribute('aria-label', 'Раздел каталога');
            var tools = element('div', 'hc-library__tools');
            var grid = element('div', 'hc-library__grid');
            var status = element('div', 'hc-library__status');
            status.setAttribute('aria-live', 'polite');
            var filters = TABS.map(defaults);
            var tabIndex = 0;
            var sort = SORTS[0];
            var session;
            var last;
            var genres;
            var countries;
            var dead = false;
            var active = false;
            var modalOpen = false;
            var nextPageTimer;
            var tabButtons = TABS.map(function (tab, index) {
                var button = control('', 'hc-library__tab menu__item', function () {
                    if (index === tabIndex) return;
                    tabIndex = index;
                    begin(button);
                });
                var icon = menuIcon();
                var use = document.createElementNS(SVG, 'use');
                use.setAttributeNS('http://www.w3.org/1999/xlink', 'xlink:href', '#sprite-' + tab.sprite);
                icon.firstChild.appendChild(use);
                addChildren(button, [icon, element('span', 'menu__text', tab.label)]);
                tabs.appendChild(button);
                button.addEventListener('focus', function () {
                    last = button;
                    revealCategory(button);
                });
                return button;
            });
            var previousTab = categoryArrow('‹', 'Предыдущая категория', -1);
            var nextTab = categoryArrow('›', 'Следующая категория', 1);
            tabs.addEventListener('scroll', updateCategoryArrows);
            var categoryResize = window.ResizeObserver && new ResizeObserver(updateCategoryArrows);
            if (categoryResize) categoryResize.observe(carousel);
            else window.addEventListener('resize', updateCategoryArrows);
            var filterButton = iconControl('hc-library__filter', openFilters,
                'M4 6h4m4 0h8M4 12h10m4 0h2M4 18h2m4 0h10M8 4v4m8 2v4m-8 2v4');
            var sortButton = iconControl('', openSort, 'M4 5h10M4 10h7M4 15h4M17 7v12m-4-4 4 4 4-4');
            var retry = control('Повторить', 'hc-library__tool hc-library__retry', function () {
                if (!session) return;
                last = retry;
                session.failed = false;
                load(session);
            });
            retry.hidden = true;
            addChildren(tools, [filterButton, sortButton]);
            addChildren(carousel, [previousTab, tabs, nextTab]);
            addChildren(header, [carousel, tools]);
            addChildren(shell, [header, grid, status, retry]);
            scroll.append(shell);
            scroll.minus();
            scroll.onEnd = loadNext;

            function loadNext() {
                if (!active || modalOpen || !session || session.failed || !session.feeds.some(remains)) return;
                load(session);
            }

            function categoryArrow(symbol, label, direction) {
                var button = element('button', 'hc-library__arrow', symbol);
                button.type = 'button';
                button.hidden = true;
                button.setAttribute('aria-label', label);
                button.addEventListener('click', function () {
                    if (button.getAttribute('aria-disabled') === 'true') return;
                    var positions = tabButtons.map(function (tab) { return tab.offsetLeft; });
                    if (direction < 0) positions.reverse();
                    var position = positions.find(function (left) {
                        return direction * (left - tabs.scrollLeft) > 1;
                    });
                    if (position !== undefined) scrollCategories(position);
                });
                return button;
            }

            function updateCategoryArrows() {
                var end = tabButtons[tabButtons.length - 1];
                var overflow = end.offsetLeft + end.offsetWidth > carousel.clientWidth + 1;
                previousTab.hidden = nextTab.hidden = !overflow;
                previousTab.setAttribute('aria-disabled', String(tabs.scrollLeft <= 1));
                nextTab.setAttribute('aria-disabled', String(tabs.scrollLeft + tabs.clientWidth >= tabs.scrollWidth - 1));
            }

            function scrollCategories(left) {
                if (tabs.scrollTo) tabs.scrollTo({ left: left });
                else tabs.scrollLeft = left;
            }

            function revealCategory(button) {
                var left = button.offsetLeft;
                if (left < tabs.scrollLeft || left + button.offsetWidth > tabs.scrollLeft + tabs.clientWidth) {
                    scrollCategories(left);
                }
            }

            function moveCategory(direction) {
                var index = tabButtons.indexOf(last);
                var target = tabButtons[index + direction];
                if (index < 0 || !target || nextTab.hidden) return false;
                refreshFocus(target);
                return true;
            }

            function element(tag, classes, text) {
                var node = document.createElement(tag);
                node.className = classes;
                if (text) node.textContent = text;
                return node;
            }

            function addChildren(parent, children) {
                children.forEach(function (child) { parent.appendChild(child); });
            }

            function control(label, classes, action) {
                var node = element('button', classes + ' selector', label);
                node.type = 'button';
                $(node).on('click hover:enter', function (event) {
                    if (app.DeviceInput.noDubleClick(event)) action();
                }).on('hover:focus', function () {
                    if (!shell.contains(node)) return;
                    last = node;
                    if (node.parentNode === tabs) revealCategory(node);
                    scroll.update(node);
                });
                return node;
            }

            function menuIcon() {
                var icon = element('span', 'menu__ico');
                icon.setAttribute('aria-hidden', 'true');
                icon.appendChild(document.createElementNS(SVG, 'svg'));
                return icon;
            }

            function iconControl(classes, action, shape) {
                var button = control('', 'hc-library__tab hc-library__icon-button menu__item ' + classes, action);
                var icon = menuIcon();
                var svg = icon.firstChild;
                var path = document.createElementNS(SVG, 'path');
                svg.setAttribute('viewBox', '0 0 24 24');
                path.setAttribute('d', shape);
                path.setAttribute('fill', 'none');
                path.setAttribute('stroke', 'currentColor');
                path.setAttribute('stroke-width', '2');
                path.setAttribute('stroke-linecap', 'round');
                path.setAttribute('stroke-linejoin', 'round');
                svg.appendChild(path);
                button.appendChild(icon);
                button.setAttribute('aria-haspopup', 'dialog');
                return button;
            }

            function refreshFocus(target) {
                if (dead || !app.Controller.own(component)) return;
                var root = scroll.render(true);
                if (target && target.parentNode === tabs) revealCategory(target);
                app.Controller.collectionSet(root, false, true);
                app.Controller.collectionFocus(target && shell.contains(target) ? target : tabButtons[tabIndex], root, true);
            }

            async function request(path, params, signal) {
                var search = new URLSearchParams(Object.assign({
                    api_key: app.TMDB.key(), language: 'ru-RU'
                }, params));
                var endpoint = path + '?' + search.toString();
                var configured = new URL(app.TMDB.api(endpoint), window.location.href);
                var url = configured.origin === window.location.origin &&
                    configured.pathname.startsWith('/homecinema-tmdb/')
                    ? configured.href : '/homecinema-tmdb/' + endpoint;
                var options = { signal: signal, credentials: 'same-origin' };
                var response;
                try {
                    response = await fetch(url, options);
                } catch (error) {
                    if ((signal && signal.aborted) || !(error instanceof TypeError)) throw error;
                }
                if (!response || [502, 503, 504].includes(response.status)) {
                    await new Promise(function (resolve) { setTimeout(resolve, 350); });
                    response = await fetch(url, options);
                }
                if (!response.ok) throw new Error('TMDB HTTP ' + response.status);
                return response.json();
            }

            function appendCard(card) {
                var title = card.title || card.name || card.original_name || card.original_title;
                var tile = control('', 'hc-library__card card', function () {
                    last = tile;
                    openCard(card);
                });
                var poster = element('span', 'hc-library__poster card__view');
                poster.appendChild(element('span', 'hc-library__placeholder', title));
                var backdrop = IMAGE_PATH.test(card.backdrop_path || '') && 't/p/w300' + card.backdrop_path;
                var portrait = IMAGE_PATH.test(card.poster_path || '') && 't/p/w342' + card.poster_path;
                if (portrait || backdrop) {
                    var image = element('img', 'hc-library__image');
                    image.alt = '';
                    image.decoding = 'async';
                    image.loading = 'lazy';
                    var fallback = portrait && backdrop;
                    image.addEventListener('error', function () {
                        if (!fallback) {
                            image.remove();
                            return;
                        }
                        image.src = app.TMDB.image(fallback);
                        fallback = false;
                    });
                    image.src = app.TMDB.image(portrait || backdrop);
                    poster.appendChild(image);
                }
                if (card.vote_average > 0) {
                    var rating = element('span', 'hc-library__rating', Number(card.vote_average).toFixed(1));
                    rating.setAttribute('aria-label', 'Рейтинг ' + rating.textContent);
                    poster.appendChild(rating);
                }
                var date = releaseDate(card, card.media_type);
                var year = element('time', 'hc-library__year', date.slice(0, 4));
                year.dateTime = date;
                var quality = card.quality || card.release_quality;
                var badge = element('span', 'card__quality hc-library__quality', quality);
                badge.hidden = !quality;
                poster.appendChild(badge);
                addChildren(tile, [poster, element('span', 'hc-library__name', title), year]);
                grid.appendChild(tile);
                return tile;
            }

            function watched(card) {
                return app.Favorite.check(card).viewed || app.Timeline.watched(card) > 0;
            }

            async function ensure(feed, current, budget) {
                if (feed.items.length || feed.page > feed.pages || budget.pages < 1) return;
                budget.pages--;
                var data = await request('discover/' + feed.kind,
                    query(current.tab, feed.kind, current.filters, current.sort, feed.page, current.cutoff), current.abort.signal);
                if (!Array.isArray(data.results)) throw new Error('Invalid catalogue page');
                feed.pages = Math.min(500, Number(data.total_pages) || 0);
                feed.page++;
                feed.items = data.results.filter(function (row) {
                    var date = releaseDate(row, feed.kind);
                    var rating = Math.round(row.vote_average * 10);
                    return Number.isInteger(row.id) && !row.adult && (row.title || row.name)
                        && /[А-Яа-яЁё]/.test(row.name || row.title)
                        && Number.isFinite(row.vote_average) && rating > 0 && rating < 100
                        && /^\d{4}-\d{2}-\d{2}$/.test(date) && date <= current.cutoff
                        && (!current.tab.animation || !current.filters.genres.length
                            || (row.genre_ids || []).some(function (id) {
                                return current.filters.genres.includes(String(id));
                            }));
                }).map(function (row) {
                    return Object.assign(row, { source: 'tmdb', media_type: feed.kind });
                });
            }

            function remains(feed) {
                return feed.items.length > 0 || feed.page <= feed.pages;
            }

            async function load(current) {
                if (!current || current.busy) return;
                current.busy = true;
                retry.hidden = true;
                status.textContent = 'Загружаем каталог…';
                var feeds = current.feeds.map(function (feed) {
                    return Object.assign({}, feed, { items: feed.items.slice() });
                });
                var cards = [];
                var taken = new Set();
                var budget = { pages: 6, candidates: 90 };
                try {
                    while (cards.length < 24 && budget.candidates > 0 && feeds.some(remains)) {
                        await Promise.all(feeds.map(function (feed) { return ensure(feed, current, budget); }));
                        if (feeds.some(function (feed) { return remains(feed) && !feed.items.length; })) {
                            if (budget.pages < 1) break;
                            continue;
                        }
                        var next = feeds.filter(function (feed) { return feed.items.length; })
                            .reduce(function (best, feed) {
                                return !best || score(feed.items[0], current.sort) > score(best.items[0], current.sort)
                                    ? feed : best;
                            }, null);
                        if (!next) break;
                        var card = next.items.shift();
                        budget.candidates--;
                        var key = card.media_type + ':' + card.id;
                        if (current.seen.has(key) || taken.has(key)) continue;
                        taken.add(key);
                        if (!current.filters.hideWatched || !watched(card)) cards.push(card);
                    }
                    if (dead || session !== current) return;
                    current.feeds = feeds;
                    taken.forEach(function (key) { current.seen.add(key); });
                    var added = cards.map(appendCard);
                    var moreAvailable = feeds.some(remains);
                    status.textContent = grid.children.length ? '' : moreAvailable
                        ? 'Ищем по этим фильтрам…' : 'По этим фильтрам ничего не найдено.';
                    if (app.Controller.own(component)) {
                        if (last === retry) refreshFocus(added[0] || grid.lastElementChild);
                        else if (added.length) app.Controller.collectionAppend(added);
                    }
                    if (moreAvailable) scheduleNext(cards.length ? 0 : 500);
                } catch (error) {
                    if (dead || session !== current) return;
                    current.failed = true;
                    status.textContent = 'Каталог временно недоступен.';
                    retry.hidden = false;
                    if (app.Controller.own(component)) {
                        if (last === retry) refreshFocus(retry);
                        else app.Controller.collectionAppend(retry);
                    }
                } finally {
                    current.busy = false;
                }
            }

            function scheduleNext(delay) {
                clearTimeout(nextPageTimer);
                nextPageTimer = setTimeout(function () {
                    if (active && scroll.isEnd()) loadNext();
                }, delay);
            }

            function begin(target) {
                clearTimeout(nextPageTimer);
                if (session) session.abort.abort();
                var tab = TABS[tabIndex];
                grid.textContent = '';
                scroll.reset();
                last = target || tabButtons[tabIndex];
                tabButtons.forEach(function (button, index) {
                    button.setAttribute('aria-pressed', String(index === tabIndex));
                });
                var active = Object.values(filters[tabIndex]).filter(function (value) {
                    return Array.isArray(value) ? !!value.length : !!value;
                }).length;
                filterButton.title = active ? 'Фильтры, выбрано ' + active : 'Фильтры';
                filterButton.setAttribute('aria-label', filterButton.title);
                filterButton.classList.toggle('hc-library__filter--active', active > 0);
                sortButton.title = 'Сортировка: ' + sort.label.toLowerCase();
                sortButton.setAttribute('aria-label', sortButton.title);
                session = { tab: tab, filters: filters[tabIndex], sort: sort, cutoff: today(), seen: new Set(),
                    abort: new AbortController(), feeds: tab.kinds.map(function (kind) {
                        return { kind: kind, page: 1, pages: 1, items: [] };
                    }) };
                refreshFocus(last);
                load(session);
            }

            function closeModal(target) {
                modalOpen = false;
                app.Modal.close();
                last = target;
                app.Controller.toggle('content');
                scheduleNext(0);
            }

            function modal(title, body, buttons, target) {
                modalOpen = true;
                app.Modal.open({ title: title, html: $(body), size: 'medium', align: 'center',
                    buttons: buttons, buttons_position: 'outside',
                    onBack: function () { closeModal(target); } });
            }

            function openSort() {
                var selected = sort;
                var panel = element('div', 'hc-library__options');
                panel.setAttribute('role', 'radiogroup');
                var rows = SORTS.map(function (option) {
                    var row = control(option.label, 'hc-library__option', function () {
                        selected = option;
                        rows.forEach(function (item, index) {
                            item.setAttribute('aria-checked', String(SORTS[index] === selected));
                        });
                    });
                    row.setAttribute('role', 'radio');
                    row.setAttribute('aria-checked', String(option === sort));
                    panel.appendChild(row);
                    return row;
                });
                modal('Сортировка', panel, [
                    { name: 'Отменить', onSelect: function () { closeModal(sortButton); } },
                    { name: 'Применить', onSelect: function () {
                        closeModal(sortButton);
                        if (sort === selected) return;
                        sort = selected;
                        begin(sortButton);
                    } }
                ], sortButton);
            }

            function openFilters() {
                var original = filters[tabIndex];
                var draft = Object.assign({}, original, { genres: original.genres.slice() });
                var panel = element('div', 'hc-library__options');
                var rows = [];
                function field(label, value, choose) {
                    var row = control('', 'hc-library__field', choose);
                    var current = element('span', 'hc-library__value');
                    addChildren(row, [element('span', '', label), current]);
                    panel.appendChild(row);
                    rows.push(function () { current.textContent = value(); });
                }
                function update() { rows.forEach(function (draw) { draw(); }); }
                function select(title, list, key) {
                    app.Select.show({
                        title: title, items: list.map(function (entry) {
                            return { title: entry.label, value: entry.value, selected: entry.value === draft[key] };
                        }),
                        onSelect: function (entry) { draft[key] = entry.value; update(); app.Modal.toggle(); },
                        onBack: function () { app.Modal.toggle(); }
                    });
                }
                function numeric(empty, values, suffix) {
                    return [{ value: '', label: empty }].concat(values.map(function (value) {
                        return { value: String(value), label: String(value) + (suffix || '') };
                    }));
                }
                async function genreOptions() {
                    if (!genres) {
                        var lists = await Promise.all(['movie', 'tv'].map(function (kind) {
                            return request('genre/' + kind + '/list', {});
                        }));
                        var all = new Map();
                        lists.forEach(function (list) {
                            (list.genres || []).forEach(function (row) { all.set(String(row.id), row.name); });
                        });
                        genres = Array.from(all).filter(function (row) { return row[0] !== '16'; })
                            .sort(function (a, b) { return a[1].localeCompare(b[1], 'ru'); });
                    }
                    if (!modalOpen || !panel.isConnected) return;
                    app.Select.show({
                        title: 'Жанры', items: [{ title: 'Готово' }].concat(genres.map(function (row) {
                            return { title: row[1], value: row[0], checkbox: true, checked: draft.genres.includes(row[0]) };
                        })),
                        onCheck: function (entry) {
                            draft.genres = draft.genres.filter(function (id) { return id !== entry.value; });
                            if (entry.checked) draft.genres.push(entry.value);
                            update();
                        },
                        onSelect: function () { app.Modal.toggle(); },
                        onBack: function () { app.Modal.toggle(); }
                    });
                }
                async function countryOptions() {
                    if (!countries) {
                        var data = await request('configuration/countries', {});
                        countries = data.map(function (row) {
                            return { value: row.iso_3166_1, label: row.native_name || row.english_name };
                        }).sort(function (a, b) { return a.label.localeCompare(b.label, 'ru'); });
                    }
                    if (modalOpen && panel.isConnected) select('Страны', [{ value: '', label: 'Все страны' }].concat(countries), 'country');
                }
                function lookup(loadOptions) {
                    return function () {
                        loadOptions().catch(function () {
                            if (panel.isConnected) app.Noty.show('Список временно недоступен.');
                        });
                    };
                }
                var yearNow = new Date().getFullYear();
                var years = Array.from({ length: yearNow - 1873 }, function (_, index) { return yearNow - index; });
                var scores = [1, 2, 3, 4, 5, 6, 7, 8, 9, 9.9];
                field('Жанры', function () {
                    if (!draft.genres.length) return 'Все';
                    return genres.filter(function (row) { return draft.genres.includes(row[0]); })
                        .map(function (row) { return row[1]; }).join(', ');
                }, lookup(genreOptions));
                field('Страны', function () {
                    if (!draft.country) return 'Все';
                    return countries.find(function (entry) { return entry.value === draft.country; }).label;
                }, lookup(countryOptions));
                field('Год выпуска от', function () { return draft.yearFrom || 'Любой'; }, function () {
                    select('Год выпуска от', numeric('Любой', years.filter(function (year) {
                        return !draft.yearTo || year <= Number(draft.yearTo);
                    })), 'yearFrom');
                });
                field('Год выпуска до', function () { return draft.yearTo || 'Любой'; }, function () {
                    select('Год выпуска до', numeric('Любой', years.filter(function (year) {
                        return !draft.yearFrom || year >= Number(draft.yearFrom);
                    })), 'yearTo');
                });
                field('Рейтинг от', function () { return draft.min || 'Любой'; }, function () {
                    select('Рейтинг от', numeric('Любой', scores.filter(function (rating) {
                        return !draft.max || rating <= Number(draft.max);
                    })), 'min');
                });
                field('Рейтинг до', function () { return draft.max || 'Любой'; }, function () {
                    select('Рейтинг до', numeric('Любой', scores.filter(function (rating) {
                        return !draft.min || rating >= Number(draft.min);
                    })), 'max');
                });
                field('Скрывать просмотренное', function () { return draft.hideWatched ? 'Да' : 'Нет'; }, function () {
                    draft.hideWatched = !draft.hideWatched;
                    update();
                });
                var languages = [
                    ['', 'Любой'], ['ru', 'Русский'], ['en', 'Английский'], ['ja', 'Японский'],
                    ['ko', 'Корейский'], ['zh', 'Китайский'], ['fr', 'Французский'], ['es', 'Испанский'],
                    ['de', 'Немецкий'], ['it', 'Итальянский'], ['hi', 'Хинди'], ['tr', 'Турецкий']
                ].map(function (entry) { return { value: entry[0], label: entry[1] }; });
                field('Язык оригинала', function () {
                    return languages.find(function (language) { return language.value === draft.language; }).label;
                }, function () { select('Язык оригинала', languages, 'language'); });
                update();
                modal('Фильтры', panel, [
                    { name: 'Сбросить', onSelect: function () { draft = defaults(); update(); } },
                    { name: 'Показать результаты', onSelect: function () {
                        filters[tabIndex] = draft;
                        closeModal(filterButton);
                        begin(filterButton);
                    } }
                ], filterButton);
            }

            this.create = function () {};
            this.start = function () {
                active = true;
                updateCategoryArrows();
                app.Controller.add('content', {
                    link: component, invisible: true,
                    toggle: function () { refreshFocus(last); },
                    left: function () {
                        if (moveCategory(-1)) return;
                        if (window.Navigator.canmove('left')) window.Navigator.move('left');
                        else app.Controller.toggle('menu');
                    },
                    right: function () {
                        if (!moveCategory(1)) window.Navigator.move('right');
                    },
                    up: function () {
                        if (window.Navigator.canmove('up')) window.Navigator.move('up');
                        else app.Controller.toggle('head');
                    },
                    down: function () {
                        if (window.Navigator.canmove('down')) window.Navigator.move('down');
                        else if (scroll.isEnd()) loadNext();
                    },
                    back: function () { app.Activity.backward(); }
                });
                app.Controller.toggle('content');
                if (!session) begin();
                else scheduleNext(0);
            };
            this.pause = function () { active = false; };
            this.render = function (native) { return scroll.render(native); };
            this.destroy = function () {
                dead = true;
                active = false;
                if (categoryResize) categoryResize.disconnect();
                else window.removeEventListener('resize', updateCategoryArrows);
                clearTimeout(nextPageTimer);
                if (session) session.abort.abort();
                scroll.destroy();
            };
        };
    }

    window.homecinemaLibrary = {
        register: function (app, openCard) {
            if (!app.Component.get(COMPONENT)) app.Component.add(COMPONENT, createLibrary(app, openCard));
        },
        open: function (app, openCard) {
            var current = app.Activity.active();
            if (current && current.component === COMPONENT) return;
            this.register(app, openCard);
            app.Activity.push({ title: 'Каталог', component: COMPONENT, source: 'tmdb', url: '', page: 1 });
        }
    };
}());
