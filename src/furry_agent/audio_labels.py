"""Japanese names of the 527 AudioSet classes CED-base reports (docs/audio-input-design.md §4.3)."""

from __future__ import annotations

_TABLE = """
Speech=話し声|Male speech, man speaking=男性の話し声|Female speech, woman speaking=女性の話し声|Child speech, kid speaking=子どもの話し声
Conversation=会話|Narration, monologue=語り・独話|Babbling=赤ちゃんの喃語|Speech synthesizer=合成音声|Shout=叫び声|Bellow=怒鳴り声
Whoop=歓声|Yell=大声|Battle cry=ときの声|Children shouting=子どもの叫び声|Screaming=悲鳴|Whispering=ささやき声|Laughter=笑い声
Baby laughter=赤ちゃんの笑い声|Giggle=くすくす笑い|Snicker=忍び笑い|Belly laugh=大笑い|Chuckle, chortle=含み笑い
Crying, sobbing=泣き声|Baby cry, infant cry=赤ちゃんの泣き声|Whimper=すすり泣き|Wail, moan=嘆き声・うめき声|Sigh=ため息
Singing=歌声|Choir=合唱|Yodeling=ヨーデル|Chant=詠唱|Mantra=読経・マントラ|Male singing=男性の歌声|Female singing=女性の歌声
Child singing=子どもの歌声|Synthetic singing=合成の歌声|Rapping=ラップ|Humming=鼻歌|Groan=うめき声|Grunt=うなり声|Whistling=口笛
Breathing=呼吸音|Wheeze=ぜいぜいという息|Snoring=いびき|Gasp=息をのむ音|Pant=荒い息|Snort=鼻を鳴らす音|Cough=せき|Throat clearing=せき払い
Sneeze=くしゃみ|Sniff=鼻をすする音|Run=走る足音|Shuffle=足を引きずる音|Walk, footsteps=足音|Chewing, mastication=かむ音|Biting=かじる音
Gargling=うがい|Stomach rumble=おなかの鳴る音|Burping, eructation=げっぷ|Hiccup=しゃっくり|Fart=おなら|Hands=手の音|Finger snapping=指を鳴らす音
Clapping=手拍子|Heart sounds, heartbeat=心音|Heart murmur=心雑音|Cheering=声援|Applause=拍手|Chatter=おしゃべり|Crowd=群衆
Hubbub, speech noise, speech babble=人のざわめき|Children playing=子どもの遊ぶ声|Animal=動物|Domestic animals, pets=ペット|Dog=犬|Bark=犬のほえる声
Yip=犬の甲高い鳴き声|Howl=遠ぼえ|Bow-wow=犬の鳴き声|Growling=動物のうなり声|Whimper (dog)=犬の鼻鳴き|Cat=猫|Purr=猫がのどを鳴らす音|Meow=猫の鳴き声
Hiss=シューという音|Caterwaul=猫のわめき声|Livestock, farm animals, working animals=家畜|Horse=馬|Clip-clop=馬のひづめの音|Neigh, whinny=馬のいななき
Cattle, bovinae=牛|Moo=牛の鳴き声|Cowbell=カウベル|Pig=豚|Oink=豚の鳴き声|Goat=ヤギ|Bleat=ヤギや羊の鳴き声|Sheep=羊|Fowl=家きん
Chicken, rooster=ニワトリ|Cluck=ニワトリのコッコッという声|Crowing, cock-a-doodle-doo=おんどりの鳴き声|Turkey=七面鳥|Gobble=七面鳥の鳴き声|Duck=アヒル・カモ
Quack=アヒルの鳴き声|Goose=ガチョウ・ガン|Honk=ガンの鳴き声|Wild animals=野生動物|Roaring cats (lions, tigers)=ライオンやトラ|Roar=猛獣のほえる声|Bird=鳥
Bird vocalization, bird call, bird song=鳥の鳴き声|Chirp, tweet=鳥のさえずり|Squawk=鳥のけたたましい声|Pigeon, dove=ハト|Coo=ハトの鳴き声|Crow=カラス
Caw=カラスの鳴き声|Owl=フクロウ|Hoot=フクロウの鳴き声|Bird flight, flapping wings=羽ばたき|Canidae, dogs, wolves=犬やオオカミ
Rodents, rats, mice=ネズミの仲間|Mouse=ネズミ|Patter=パタパタという音|Insect=虫|Cricket=コオロギ|Mosquito=蚊|Fly, housefly=ハエ|Buzz=ブーンという音
Bee, wasp, etc.=ハチ|Frog=カエル|Croak=カエルの鳴き声|Snake=ヘビ|Rattle=ガラガラという音|Whale vocalization=クジラの声|Music=音楽
Musical instrument=楽器|Plucked string instrument=撥弦楽器|Guitar=ギター|Electric guitar=エレキギター|Bass guitar=ベースギター|Acoustic guitar=アコースティックギター
Steel guitar, slide guitar=スチールギター|Tapping (guitar technique)=ギターのタッピング|Strum=ギターのかき鳴らし|Banjo=バンジョー|Sitar=シタール
Mandolin=マンドリン|Zither=ツィター・琴|Ukulele=ウクレレ|Keyboard (musical)=鍵盤楽器|Piano=ピアノ|Electric piano=電子ピアノ|Organ=オルガン
Electronic organ=電子オルガン|Hammond organ=ハモンドオルガン|Synthesizer=シンセサイザー|Sampler=サンプラー|Harpsichord=チェンバロ|Percussion=打楽器
Drum kit=ドラムセット|Drum machine=ドラムマシン|Drum=太鼓|Snare drum=スネアドラム|Rimshot=リムショット|Drum roll=ドラムロール|Bass drum=バスドラム
Timpani=ティンパニ|Tabla=タブラ|Cymbal=シンバル|Hi-hat=ハイハット|Wood block=ウッドブロック|Tambourine=タンバリン|Rattle (instrument)=ラトル（楽器）
Maraca=マラカス|Gong=どら|Tubular bells=チューブラーベル|Mallet percussion=鍵盤打楽器|Marimba, xylophone=マリンバ・木琴|Glockenspiel=グロッケンシュピール
Vibraphone=ビブラフォン|Steelpan=スティールパン|Orchestra=オーケストラ|Brass instrument=金管楽器|French horn=ホルン|Trumpet=トランペット|Trombone=トロンボーン
Bowed string instrument=擦弦楽器|String section=弦楽合奏|Violin, fiddle=バイオリン|Pizzicato=ピチカート|Cello=チェロ|Double bass=コントラバス
Wind instrument, woodwind instrument=木管楽器|Flute=フルート|Saxophone=サックス|Clarinet=クラリネット|Harp=ハープ|Bell=鐘・ベル|Church bell=教会の鐘
Jingle bell=鈴|Bicycle bell=自転車のベル|Tuning fork=音さ|Chime=チャイム|Wind chime=風鈴・ウインドチャイム|Change ringing (campanology)=鐘の連打
Harmonica=ハーモニカ|Accordion=アコーディオン|Bagpipes=バグパイプ|Didgeridoo=ディジュリドゥ|Shofar=角笛|Theremin=テルミン|Singing bowl=シンギングボウル
Scratching (performance technique)=レコードのスクラッチ|Pop music=ポップス|Hip hop music=ヒップホップ|Beatboxing=ビートボックス|Rock music=ロック
Heavy metal=ヘビーメタル|Punk rock=パンクロック|Grunge=グランジ|Progressive rock=プログレッシブロック|Rock and roll=ロックンロール
Psychedelic rock=サイケデリックロック|Rhythm and blues=リズム・アンド・ブルース|Soul music=ソウル|Reggae=レゲエ|Country=カントリー音楽|Swing music=スウィング
Bluegrass=ブルーグラス|Funk=ファンク|Folk music=民族音楽・フォーク|Middle Eastern music=中東の音楽|Jazz=ジャズ|Disco=ディスコ|Classical music=クラシック音楽
Opera=オペラ|Electronic music=電子音楽|House music=ハウス|Techno=テクノ|Dubstep=ダブステップ|Drum and bass=ドラムンベース|Electronica=エレクトロニカ
Electronic dance music=EDM|Ambient music=アンビエント|Trance music=トランス|Music of Latin America=ラテン音楽|Salsa music=サルサ|Flamenco=フラメンコ
Blues=ブルース|Music for children=子ども向けの音楽|New-age music=ニューエイジ|Vocal music=声楽|A capella=アカペラ|Music of Africa=アフリカの音楽
Afrobeat=アフロビート|Christian music=キリスト教の音楽|Gospel music=ゴスペル|Music of Asia=アジアの音楽|Carnatic music=南インド古典音楽
Music of Bollywood=ボリウッドの音楽|Ska=スカ|Traditional music=伝統音楽|Independent music=インディーズ音楽|Song=歌|Background music=BGM|Theme music=テーマ曲
Jingle (music)=ジングル|Soundtrack music=サウンドトラック|Lullaby=子守歌|Video game music=ゲーム音楽|Christmas music=クリスマスの音楽|Dance music=ダンス音楽
Wedding music=結婚式の音楽|Happy music=楽しげな音楽|Funny music=こっけいな音楽|Sad music=悲しげな音楽|Tender music=やさしい音楽|Exciting music=高揚感のある音楽
Angry music=激しい音楽|Scary music=不気味な音楽|Wind=風|Rustling leaves=葉ずれ|Wind noise (microphone)=マイクの風切り音|Thunderstorm=雷雨|Thunder=雷
Water=水音|Rain=雨|Raindrop=雨粒の音|Rain on surface=雨が打ちつける音|Stream=小川|Waterfall=滝|Ocean=海|Waves, surf=波|Steam=蒸気の音
Gurgling=ゴボゴボという水音|Fire=火|Crackle=パチパチという音|Vehicle=乗り物|Boat, Water vehicle=船・ボート|Sailboat, sailing ship=帆船
Rowboat, canoe, kayak=手こぎボート|Motorboat, speedboat=モーターボート|Ship=大型船|Motor vehicle (road)=自動車類|Car=車
Vehicle horn, car horn, honking=車のクラクション|Toot=短い警笛|Car alarm=車の盗難警報|Power windows, electric windows=パワーウインドウ|Skidding=タイヤの横すべり
Tire squeal=タイヤのきしむ音|Car passing by=車の通過音|Race car, auto racing=レーシングカー|Truck=トラック|Air brake=エアブレーキ|Air horn, truck horn=トラックの警笛
Reversing beeps=バックの警告音|Ice cream truck, ice cream van=アイスクリーム販売車|Bus=バス|Emergency vehicle=緊急車両|Police car (siren)=パトカーのサイレン
Ambulance (siren)=救急車のサイレン|Fire engine, fire truck (siren)=消防車のサイレン|Motorcycle=バイク|Traffic noise, roadway noise=道路の騒音|Rail transport=鉄道
Train=電車・列車|Train whistle=汽笛|Train horn=電車の警笛|Railroad car, train wagon=鉄道車両|Train wheels squealing=車輪のきしむ音
Subway, metro, underground=地下鉄|Aircraft=航空機|Aircraft engine=航空機のエンジン|Jet engine=ジェットエンジン|Propeller, airscrew=プロペラ|Helicopter=ヘリコプター
Fixed-wing aircraft, airplane=飛行機|Bicycle=自転車|Skateboard=スケートボード|Engine=エンジン|Light engine (high frequency)=小型エンジン
Dental drill, dentist's drill=歯科用ドリル|Lawn mower=芝刈り機|Chainsaw=チェーンソー|Medium engine (mid frequency)=中型エンジン|Heavy engine (low frequency)=大型エンジン
Engine knocking=エンジンのノッキング|Engine starting=エンジンの始動|Idling=アイドリング|Accelerating, revving, vroom=エンジンの加速・空ぶかし|Door=ドア
Doorbell=呼び鈴|Ding-dong=ピンポンという音|Sliding door=引き戸|Slam=バタンと閉まる音|Knock=ノック|Tap=軽くたたく音|Squeak=キーキーいう音
Cupboard open or close=戸棚の開閉|Drawer open or close=引き出しの開閉|Dishes, pots, and pans=食器や鍋の音|Cutlery, silverware=ナイフやフォークの音
Chopping (food)=食材を刻む音|Frying (food)=いため物・揚げ物の音|Microwave oven=電子レンジ|Blender=ミキサー|Water tap, faucet=蛇口の水音
Sink (filling or washing)=流しの水音|Bathtub (filling or washing)=浴槽の水音|Hair dryer=ドライヤー|Toilet flush=トイレの流水音|Toothbrush=歯みがき
Electric toothbrush=電動歯ブラシ|Vacuum cleaner=掃除機|Zipper (clothing)=ファスナー|Keys jangling=鍵の音|Coin (dropping)=硬貨の落ちる音|Scissors=はさみ
Electric shaver, electric razor=電気シェーバー|Shuffling cards=カードを切る音|Typing=タイピング|Typewriter=タイプライター|Computer keyboard=パソコンのキーボード
Writing=筆記音|Alarm=警報・アラーム|Telephone=電話|Telephone bell ringing=電話のベル|Ringtone=着信音|Telephone dialing, DTMF=電話のプッシュ音|Dial tone=発信音
Busy signal=話し中の音|Alarm clock=目覚まし時計|Siren=サイレン|Civil defense siren=防災サイレン|Buzzer=ブザー|Smoke detector, smoke alarm=煙感知器の警報
Fire alarm=火災報知器|Foghorn=霧笛|Whistle=笛|Steam whistle=蒸気笛|Mechanisms=機械の動作音|Ratchet, pawl=ラチェット|Clock=時計|Tick=カチッという音
Tick-tock=時計の秒針の音|Gears=歯車|Pulleys=滑車|Sewing machine=ミシン|Mechanical fan=扇風機・換気扇|Air conditioning=エアコン|Cash register=レジ
Printer=プリンター|Camera=カメラ|Single-lens reflex camera=一眼レフのシャッター|Tools=工具|Hammer=金づち|Jackhammer=削岩機|Sawing=のこぎり
Filing (rasp)=やすりがけ|Sanding=研磨|Power tool=電動工具|Drill=ドリル|Explosion=爆発|Gunshot, gunfire=銃声|Machine gun=機関銃|Fusillade=一斉射撃
Artillery fire=砲撃|Cap gun=おもちゃのピストル|Fireworks=花火|Firecracker=爆竹|Burst, pop=破裂音|Eruption=噴出音|Boom=ドーンという音|Wood=木の音
Chop=たたき切る音|Splinter=木の裂ける音|Crack=ひび割れる音|Glass=ガラス|Chink, clink=カチンという音|Shatter=砕け散る音|Liquid=液体|Splash, splatter=水しぶき
Slosh=液体の揺れる音|Squish=ぐちゃっという音|Drip=しずくの音|Pour=注ぐ音|Trickle, dribble=ちょろちょろ流れる音|Gush=勢いよく流れる音|Fill (with liquid)=液体を満たす音
Spray=スプレー|Pump (liquid)=ポンプ|Stir=かき混ぜる音|Boiling=沸騰|Sonar=ソナー|Arrow=矢の音|Whoosh, swoosh, swish=ヒュッという風切り音
Thump, thud=ドスンという音|Thunk=ゴトンという音|Electronic tuner=チューナー|Effects unit=エフェクター|Chorus effect=コーラス効果|Basketball bounce=バスケットボールの弾む音
Bang=バンという音|Slap, smack=平手打ちのような音|Whack, thwack=強くたたく音|Smash, crash=衝突・破壊音|Breaking=壊れる音|Bouncing=弾む音|Whip=むち
Flap=はためく音|Scratch=ひっかく音|Scrape=こする音|Rub=さする音|Roll=転がる音|Crushing=押しつぶす音|Crumpling, crinkling=くしゃくしゃにする音|Tearing=破る音
Beep, bleep=ビープ音|Ping=ピンという音|Ding=チンという音|Clang=ガランという金属音|Squeal=甲高くきしむ音|Creak=ギシギシいう音|Rustle=カサカサいう音
Whir=機械の回転音|Clatter=ガチャガチャいう音|Sizzle=ジュージューいう音|Clicking=カチカチいう音|Clickety-clack=カタカタいう音|Rumble=ゴロゴロという低い音
Plop=ポチャンという音|Jingle, tinkle=チリンチリンという音|Hum=うなるような低い音|Zing=ビュッという音|Boing=ボヨンという音|Crunch=バリバリいう音|Silence=無音
Sine wave=正弦波|Harmonic=倍音|Chirp tone=チャープ音|Sound effect=効果音|Pulse=パルス音|Inside, small room=小さな室内|Inside, large room or hall=広い室内・ホール
Inside, public space=屋内の公共空間|Outside, urban or manmade=屋外（市街地）|Outside, rural or natural=屋外（自然）|Reverberation=残響|Echo=こだま|Noise=雑音
Environmental noise=環境騒音|Static=ザーという雑音|Mains hum=電源のハム音|Distortion=ひずみ|Sidetone=側音|Cacophony=騒がしい音の重なり|White noise=ホワイトノイズ
Pink noise=ピンクノイズ|Throbbing=脈打つような音|Vibration=振動音|Television=テレビ|Radio=ラジオ|Field recording=野外録音
"""

JAPANESE = dict(item.split("=", 1) for line in _TABLE.strip().splitlines() for item in line.split("|"))


def japanese(label: str) -> str:
    return JAPANESE.get(label, label)
