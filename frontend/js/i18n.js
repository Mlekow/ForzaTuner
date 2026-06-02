const DICT = {
  zh: {
    // Header
    app_title: 'ForzaTuner',
    btn_theme: '切换主题',
    btn_lang: 'EN',
    status_disconnected: '未连接游戏',
    status_menu: '已连接・菜单中',

    // HUD Mode
    tab_hud: '战斗 HUD',
    lbl_speed: '车速',
    lbl_rpm: '转速',
    lbl_gear: '档位',
    unit_kmh: 'km/h',
    
    // Pit Lane Mode (Top-down car)
    tab_pit: '底盘监控',
    lbl_fl: '前左 FL',
    lbl_fr: '前右 FR',
    lbl_rl: '后左 RL',
    lbl_rr: '后右 RR',
    lbl_susp_travel: '悬架行程',
    lbl_tire_temp: '胎温',
    
    // Car Info
    lbl_car_info: '车辆数据',
    lbl_car_name: '车型',
    lbl_class: '级别',
    lbl_pi: 'PI值',
    lbl_drivetrain: '驱动',
    lbl_power: '马力',
    lbl_torque: '扭矩',
    
    // Calculator
    tab_calc: '调校计算',
    lbl_weight: '整备质量 (lbs)',
    lbl_weight_dist: '前轴重量比 (%)',
    lbl_mode: '调校用途',
    mode_track: '赛道',
    mode_street: '街道',
    mode_drift: '漂移',
    mode_rally: '拉力赛',
    btn_calculate: '✦ 计算调校',
    
    // AI
    tab_ai: 'AI 助手',
    ai_title: '调校诊断 AI',
    ai_desc: '由 Gemini CLI 驱动',
    ai_placeholder: '询问关于车辆推头、甩尾的问题...',
    
    // General
    unknown_car: '未知车型'
  },
  en: {
    app_title: 'ForzaTuner',
    btn_theme: 'Toggle Theme',
    btn_lang: '中',
    status_disconnected: 'Not Connected',
    status_menu: 'Connected (Menu)',

    tab_hud: 'Combat HUD',
    lbl_speed: 'SPEED',
    lbl_rpm: 'RPM',
    lbl_gear: 'GEAR',
    unit_kmh: 'km/h',

    tab_pit: 'Chassis Monitor',
    lbl_fl: 'Front L',
    lbl_fr: 'Front R',
    lbl_rl: 'Rear L',
    lbl_rr: 'Rear R',
    lbl_susp_travel: 'Suspension',
    lbl_tire_temp: 'Tire Temp',

    lbl_car_info: 'Car Data',
    lbl_car_name: 'Model',
    lbl_class: 'Class',
    lbl_pi: 'PI',
    lbl_drivetrain: 'Drivetrain',
    lbl_power: 'Power',
    lbl_torque: 'Torque',

    tab_calc: 'Tuning Calc',
    lbl_weight: 'Weight (lbs)',
    lbl_weight_dist: 'Front Weight (%)',
    lbl_mode: 'Discipline',
    mode_track: 'Track',
    mode_street: 'Street',
    mode_drift: 'Drift',
    mode_rally: 'Rally',
    btn_calculate: '✦ Calculate',

    tab_ai: 'AI Assistant',
    ai_title: 'Tuning AI',
    ai_desc: 'Powered by Gemini CLI',
    ai_placeholder: 'Ask about understeer, oversteer...',

    unknown_car: 'Unknown Car'
  }
};

class I18nManager {
  constructor() {
    this.lang = localStorage.getItem('ft_lang') || 'zh';
    this.applyLanguage();
  }

  toggle() {
    this.lang = this.lang === 'zh' ? 'en' : 'zh';
    localStorage.setItem('ft_lang', this.lang);
    this.applyLanguage();
  }

  get(key) {
    return DICT[this.lang][key] || key;
  }

  applyLanguage() {
    document.documentElement.lang = this.lang;
    document.querySelectorAll('[data-i18n]').forEach(el => {
      const key = el.getAttribute('data-i18n');
      if (DICT[this.lang][key]) {
        if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') {
          el.placeholder = DICT[this.lang][key];
        } else {
          el.textContent = DICT[this.lang][key];
        }
      }
    });
    // Dispatch event so other components can re-render dynamic text
    window.dispatchEvent(new Event('languagechange'));
  }
}

window.i18n = new I18nManager();
